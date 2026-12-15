import logging
from datetime import datetime

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_round

from ..parsers.walls_dms import pcs_from_name

_logger = logging.getLogger(__name__)

DOZEN = 12


class FakturImport(models.Model):
    _name = "faktur.import"
    _description = "Imported Distributor Faktur"
    _inherit = ["mail.thread"]
    _order = "invoice_date desc, name desc, id desc"

    name = fields.Char("No. Faktur", required=True, readonly=True, index=True)
    source_id = fields.Many2one(
        "faktur.source", required=True, ondelete="restrict", readonly=True)
    company_id = fields.Many2one(
        related="source_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    state = fields.Selection([
        ("draft", "Needs Fixing"),
        ("review", "To Review"),
        ("ready", "Ready"),
        ("done", "Imported"),
        ("cancel", "Cancelled"),
    ], default="draft", required=True, tracking=True, index=True,
        help="Needs Fixing: a customer or product could not be matched.\n"
             "To Review: everything matched but the totals differ from the "
             "PDF, or the faktur has a discount / bonus.\n"
             "Ready: everything matches, document can be created.")
    issues = fields.Text(readonly=True)

    # --- header from PDF -------------------------------------------------
    customer_code = fields.Char("Outlet Code", readonly=True, index=True)
    customer_name = fields.Char("Outlet Name", readonly=True)
    customer_address = fields.Char(readonly=True)
    partner_id = fields.Many2one(
        "res.partner", string="Customer", tracking=True,
        check_company=True,
        domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    salesman = fields.Char(readonly=True)
    vehicle = fields.Char(readonly=True)
    driver = fields.Char(readonly=True)
    payment_method = fields.Char("Cara Bayar", readonly=True)
    invoice_date = fields.Date("TGL Faktur")
    due_date = fields.Date("TGL Jatuh Tempo")

    # --- amounts printed on the PDF -------------------------------------
    pdf_untaxed = fields.Monetary("PDF DPP", readonly=True)
    pdf_tax = fields.Monetary("PDF PPN", readonly=True)
    pdf_total = fields.Monetary("PDF Total", readonly=True)
    pdf_discount = fields.Monetary("PDF Special Discount", readonly=True)
    pdf_bonus = fields.Monetary("PDF Bonus Barang", readonly=True)

    # --- amounts computed by Odoo ---------------------------------------
    calc_untaxed = fields.Monetary("Odoo DPP", readonly=True)
    calc_tax = fields.Monetary("Odoo PPN", readonly=True)
    calc_total = fields.Monetary("Odoo Total", readonly=True)
    diff_total = fields.Monetary(
        "Difference", compute="_compute_diff", store=True)

    line_ids = fields.One2many("faktur.import.line", "faktur_id", string="Lines")
    line_count = fields.Integer(compute="_compute_line_count")
    attachment_id = fields.Many2one("ir.attachment", "Source PDF", readonly=True)
    move_id = fields.Many2one("account.move", "Invoice", readonly=True, copy=False)
    sale_order_id = fields.Many2one("sale.order", "Sales Order", readonly=True, copy=False)

    _unique_faktur = models.Constraint(
        "UNIQUE(source_id, name)",
        "This faktur number was already imported for this source.",
    )

    @api.depends("calc_total", "pdf_total")
    def _compute_diff(self):
        for rec in self:
            rec.diff_total = (rec.calc_total or 0.0) - (rec.pdf_total or 0.0)

    def _compute_line_count(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)

    # ------------------------------------------------------------------
    # creation from parsed data
    # ------------------------------------------------------------------
    @api.model
    def _parse_date(self, value, fmt):
        if not value:
            return False
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            return False

    @api.model
    def _create_from_parsed(self, source, parsed, attachment=None):
        """Create (or skip duplicates) from parser dicts.

        Returns (created_records, skipped_numbers).
        """
        created = self.browse()
        skipped = []
        existing = set(self.with_context(active_test=False).search([
            ("source_id", "=", source.id),
            ("name", "in", [p["number"] for p in parsed]),
        ]).mapped("name"))
        for fk in parsed:
            if fk["number"] in existing:
                skipped.append(fk["number"])
                continue
            vals = {
                "name": fk["number"],
                "source_id": source.id,
                "customer_code": fk["customer_code"],
                "customer_name": fk["customer_name"],
                "customer_address": ", ".join(fk["customer_address"]) or False,
                "salesman": fk["salesman"],
                "vehicle": fk["vehicle"],
                "driver": fk["driver"],
                "payment_method": fk["payment_method"],
                "invoice_date": self._parse_date(fk["invoice_date"], source.date_format),
                "due_date": self._parse_date(fk["due_date"], source.date_format),
                "pdf_untaxed": fk["dpp"] or 0.0,
                "pdf_tax": fk["ppn"] or 0.0,
                "pdf_total": fk["total"] or fk["jumlah"] or 0.0,
                "pdf_discount": fk["discount"],
                "pdf_bonus": fk["bonus"],
                "attachment_id": attachment.id if attachment else False,
                "line_ids": [Command.create({
                    "sequence": i,
                    "product_code": ln["product_code"],
                    "product_name": ln["product_name"],
                    "qty_case": ln["qty_case"],
                    "qty_dozen": ln["qty_dozen"],
                    "qty_unit": ln["qty_unit"],
                    "pdf_case_price": ln["case_price_incl"],
                    "pdf_amount": ln["amount"],
                }) for i, ln in enumerate(fk["lines"], start=1)],
            }
            rec = self.create(vals)
            existing.add(fk["number"])
            created |= rec
        created.action_check()
        return created, skipped

    # ------------------------------------------------------------------
    # matching & validation
    # ------------------------------------------------------------------
    def _find_partner(self):
        self.ensure_one()
        if not self.customer_code:
            return self.env["res.partner"]
        return self.env["res.partner"].search([
            ("ref", "=", self.customer_code),
            "|", ("company_id", "=", False), ("company_id", "=", self.company_id.id),
        ], limit=1)

    def _create_partner(self):
        self.ensure_one()
        return self.env["res.partner"].create({
            "name": self.customer_name or self.customer_code,
            "ref": self.customer_code,
            "street": self.customer_address or False,
            "customer_rank": 1,
            "company_id": False,
        })

    def action_check(self):
        """(Re)match customers and products, recompute and validate amounts."""
        for rec in self.filtered(lambda r: r.state not in ("done", "cancel")):
            rec._check_one()
        return True

    def _check_one(self):
        self.ensure_one()
        source = self.source_id
        blocking, warnings = [], []

        if not self.partner_id:
            partner = self._find_partner()
            if not partner and source.create_missing_partner and self.customer_code:
                partner = self._create_partner()
                self.message_post(body=_("Created customer %s.", partner.display_name))
            self.partner_id = partner
        if not self.partner_id:
            blocking.append(_("Customer with Reference '%s' not found.", self.customer_code))
        if not self.invoice_date:
            blocking.append(_("Could not read TGL Faktur (check date format on the source)."))
        if not self.line_ids:
            blocking.append(_("No product lines found in the PDF."))

        tax = source._get_tax()
        if not tax:
            blocking.append(_("No sales tax configured on source '%s'.", source.name))

        for line in self.line_ids:
            line._match_product()
            line._compute_price(tax)
            if not line.product_id:
                blocking.append(_("Product %(code)s %(name)s not found (Internal Reference).",
                                  code=line.product_code, name=line.product_name))
            elif not line.pcs_per_case:
                blocking.append(_("Pcs per case unknown for %s.", line.product_code))
            elif line.price_warning:
                warnings.append(line.price_warning)

        untaxed = sum(self.line_ids.mapped("subtotal"))
        currency = self.currency_id
        if tax:
            res = tax.with_company(self.company_id).compute_all(
                untaxed, currency=currency, quantity=1.0)
            calc_tax = res["total_included"] - res["total_excluded"]
        else:
            calc_tax = 0.0
        self.write({
            "calc_untaxed": currency.round(untaxed),
            "calc_tax": currency.round(calc_tax),
            "calc_total": currency.round(untaxed + calc_tax),
        })

        tol = source.tolerance
        if self.pdf_untaxed and abs(self.calc_untaxed - self.pdf_untaxed) > tol:
            warnings.append(_("DPP differs: Odoo %(o)s vs PDF %(p)s.",
                              o=self.calc_untaxed, p=self.pdf_untaxed))
        if self.pdf_total and abs(self.calc_total - self.pdf_total) > tol:
            warnings.append(_("Total differs: Odoo %(o)s vs PDF %(p)s.",
                              o=self.calc_total, p=self.pdf_total))
        if self.pdf_discount:
            warnings.append(_("Faktur has a Special Discount of %s: not imported automatically.",
                              self.pdf_discount))
        if self.pdf_bonus:
            warnings.append(_("Faktur has Bonus Barang of %s: not imported automatically.",
                              self.pdf_bonus))

        if blocking:
            state = "draft"
        elif warnings:
            state = "review"
        else:
            state = "ready"
        self.write({
            "state": state,
            "issues": "\n".join(blocking + warnings) or False,
        })

    # ------------------------------------------------------------------
    # document creation
    # ------------------------------------------------------------------
    def action_create_document(self):
        """Button: create for ready/review fakturs (review = user accepted)."""
        todo = self.filtered(lambda r: r.state in ("ready", "review"))
        if not todo:
            raise UserError(_("Nothing to import: fix the fakturs marked 'Needs Fixing' first."))
        for rec in todo:
            rec._create_document(auto_post=rec.source_id.auto_post and rec.state == "ready")
        return self._action_open_documents(todo)

    def _auto_process(self):
        """Called after upload: only 'ready' fakturs, only if source allows."""
        for rec in self.filtered(lambda r: r.state == "ready" and r.source_id.auto_create):
            try:
                with self.env.cr.savepoint():
                    rec._create_document(auto_post=rec.source_id.auto_post)
            except Exception as e:  # noqa: BLE001
                _logger.exception("Faktur %s: document creation failed", rec.name)
                rec.write({"state": "review", "issues": _("Creation failed: %s", e)})

    def _line_tax_field(self, model):
        return "tax_ids" if "tax_ids" in self.env[model]._fields else "tax_id"

    def _create_document(self, auto_post=False):
        self.ensure_one()
        if self.source_id.document_type == "sale_order":
            self._create_sale_order(confirm=auto_post)
        else:
            self._create_invoice(post=auto_post)
        self.state = "done"

    def _create_invoice(self, post=False):
        source = self.source_id
        tax = source._get_tax()
        line_vals = []
        for line in self.line_ids:
            vals = {
                "product_id": line.product_id.id,
                "name": line._invoice_label(),
                "quantity": line.quantity,
                "price_unit": line.price_unit,
                "tax_ids": [Command.set(tax.ids)],
            }
            if source.analytic_distribution:
                vals["analytic_distribution"] = source.analytic_distribution
            line_vals.append(Command.create(vals))
        move_vals = {
            "move_type": "out_invoice",
            "company_id": self.company_id.id,
            "partner_id": self.partner_id.id,
            "invoice_date": self.invoice_date,
            "ref": self.name,
            "payment_reference": self.name,
            "invoice_origin": "%s %s" % (source.name, self.name),
            "invoice_line_ids": line_vals,
        }
        if source.journal_id:
            move_vals["journal_id"] = source.journal_id.id
        if source.sales_team_id:
            move_vals["team_id"] = source.sales_team_id.id
        if self.due_date:
            move_vals["invoice_payment_term_id"] = False
            move_vals["invoice_date_due"] = self.due_date
        move = self.env["account.move"].with_company(self.company_id).create(move_vals)
        self.move_id = move

        ok = self._amounts_match(move.amount_untaxed, move.amount_total)
        if post and ok:
            move.action_post()
        elif post:
            self.message_post(body=_(
                "Invoice left in draft: total %(o)s differs from PDF %(p)s.",
                o=move.amount_total, p=self.pdf_total))
        move.message_post(body=_("Imported from %(src)s faktur %(no)s.",
                                 src=source.name, no=self.name))
        return move

    def _create_sale_order(self, confirm=False):
        source = self.source_id
        tax = source._get_tax()
        tax_field = self._line_tax_field("sale.order.line")
        lines = []
        for line in self.line_ids:
            vals = {
                "product_id": line.product_id.id,
                "name": line._invoice_label(),
                "product_uom_qty": line.quantity,
                "price_unit": line.price_unit,
                tax_field: [Command.set(tax.ids)],
            }
            if source.analytic_distribution:
                vals["analytic_distribution"] = source.analytic_distribution
            lines.append(Command.create(vals))
        so_vals = {
            "company_id": self.company_id.id,
            "partner_id": self.partner_id.id,
            "client_order_ref": self.name,
            "origin": "%s %s" % (source.name, self.name),
            "date_order": fields.Datetime.to_datetime(self.invoice_date),
            "order_line": lines,
        }
        if source.sales_team_id:
            so_vals["team_id"] = source.sales_team_id.id
        order = self.env["sale.order"].with_company(self.company_id).create(so_vals)
        # creating lines recomputes price from pricelist: force our price back
        for so_line, line in zip(order.order_line, self.line_ids):
            if so_line.price_unit != line.price_unit:
                so_line.price_unit = line.price_unit
        self.sale_order_id = order
        if confirm and self._amounts_match(order.amount_untaxed, order.amount_total):
            order.action_confirm()
        order.message_post(body=_("Imported from %(src)s faktur %(no)s.",
                                  src=source.name, no=self.name))
        return order

    def _amounts_match(self, untaxed, total):
        tol = self.source_id.tolerance
        ok_untaxed = not self.pdf_untaxed or abs(untaxed - self.pdf_untaxed) <= tol
        ok_total = not self.pdf_total or abs(total - self.pdf_total) <= tol
        return ok_untaxed and ok_total

    # ------------------------------------------------------------------
    # misc actions
    # ------------------------------------------------------------------
    def action_cancel(self):
        if self.filtered(lambda r: r.state == "done"):
            raise UserError(_("Imported fakturs cannot be cancelled here; "
                              "cancel the invoice / sales order instead."))
        self.write({"state": "cancel"})

    def action_reset(self):
        self.filtered(lambda r: r.state == "cancel").write({"state": "draft"})
        self.action_check()

    def _action_open_documents(self, recs):
        moves = recs.mapped("move_id")
        orders = recs.mapped("sale_order_id")
        if moves:
            action = self.env["ir.actions.act_window"]._for_xml_id(
                "account.action_move_out_invoice_type")
            action["domain"] = [("id", "in", moves.ids)]
            action["context"] = {"default_move_type": "out_invoice"}
            return action
        if orders:
            action = self.env["ir.actions.act_window"]._for_xml_id(
                "sale.action_orders")
            action["domain"] = [("id", "in", orders.ids)]
            return action
        return True

    def action_open_document(self):
        self.ensure_one()
        record = self.move_id or self.sale_order_id
        if not record:
            return True
        return {
            "type": "ir.actions.act_window",
            "res_model": record._name,
            "res_id": record.id,
            "view_mode": "form",
        }


class FakturImportLine(models.Model):
    _name = "faktur.import.line"
    _description = "Imported Distributor Faktur Line"
    _order = "faktur_id, sequence, id"

    faktur_id = fields.Many2one("faktur.import", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="faktur_id.company_id", store=True)
    currency_id = fields.Many2one(related="faktur_id.currency_id")
    sequence = fields.Integer()
    product_code = fields.Char("PCODE", readonly=True)
    product_name = fields.Char("Nama Barang", readonly=True)
    product_id = fields.Many2one("product.product", check_company=True)

    qty_case = fields.Integer("KRT", readonly=True)
    qty_dozen = fields.Integer("LSN", readonly=True)
    qty_unit = fields.Integer("SAT", readonly=True)
    pcs_per_case = fields.Integer("Pcs/Case")
    quantity = fields.Float(
        "Qty (pcs)", compute="_compute_quantity", store=True, digits="Product Unit")

    pdf_case_price = fields.Monetary("PDF Price/Case incl. PPN", readonly=True)
    pdf_amount = fields.Monetary("PDF Jumlah", readonly=True)
    price_unit = fields.Float("Price/pcs excl. tax", digits="Product Price")
    subtotal = fields.Monetary(compute="_compute_subtotal", store=True)
    price_warning = fields.Char(readonly=True)

    @api.depends("qty_case", "qty_dozen", "qty_unit", "pcs_per_case")
    def _compute_quantity(self):
        for line in self:
            line.quantity = (line.qty_case * (line.pcs_per_case or 0)
                             + line.qty_dozen * DOZEN + line.qty_unit)

    @api.depends("quantity", "price_unit")
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.currency_id.round(line.quantity * line.price_unit) \
                if line.currency_id else line.quantity * line.price_unit

    def _match_product(self):
        for line in self:
            if not line.product_id and line.product_code:
                line.product_id = self.env["product.product"].search([
                    ("default_code", "=", line.product_code),
                    "|", ("company_id", "=", False),
                    ("company_id", "=", line.company_id.id),
                ], limit=1)
            pcs = line.product_id.product_tmpl_id.faktur_pcs_per_case \
                or pcs_from_name(line.product_name) \
                or pcs_from_name(line.product_id.name)
            if pcs and line.pcs_per_case != pcs:
                line.pcs_per_case = pcs

    def _compute_price(self, tax):
        """Set price_unit (per piece, excl. tax) and a warning if the PDF
        price disagrees with the Odoo price."""
        for line in self:
            line.price_warning = False
            if not line.product_id or not line.pcs_per_case:
                continue
            rate = tax.amount / 100.0 if tax and tax.amount_type == "percent" else 0.0
            pdf_case_excl = line.pdf_case_price / (1 + rate) if line.pdf_case_price else 0.0
            tmpl = line.product_id.product_tmpl_id
            if line.faktur_id.source_id.price_source == "pdf" and pdf_case_excl:
                price = pdf_case_excl / line.pcs_per_case
            elif tmpl.faktur_case_price:
                price = tmpl.faktur_case_price / line.pcs_per_case
            else:
                price = line.product_id.lst_price
            prec = self.env["decimal.precision"].precision_get("Product Price")
            line.price_unit = float_round(price, precision_digits=prec)

            if pdf_case_excl:
                odoo_case_incl = line.price_unit * line.pcs_per_case * (1 + rate)
                if abs(odoo_case_incl - line.pdf_case_price) > 1.0:
                    line.price_warning = _(
                        "%(code)s price differs: Odoo %(o).0f vs PDF %(p).0f per case incl. tax.",
                        code=line.product_code, o=odoo_case_incl, p=line.pdf_case_price)

    def _invoice_label(self):
        self.ensure_one()
        return "[%s] %s (%s.%s.%s)" % (
            self.product_code, self.product_id.name or self.product_name,
            self.qty_case, self.qty_dozen, self.qty_unit)
