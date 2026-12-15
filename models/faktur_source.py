from odoo import api, fields, models


class FakturSource(models.Model):
    _name = "faktur.source"
    _description = "Faktur Import Source"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company,
    )
    parser = fields.Selection(
        [("walls_dms", "Walls / Unilever DMS faktur PDF")],
        required=True, default="walls_dms",
    )

    # --- what to create -------------------------------------------------
    document_type = fields.Selection(
        [("invoice", "Customer Invoice"), ("sale_order", "Sales Order")],
        required=True, default="invoice",
        help="Customer Invoice: accounting only, no stock moves.\n"
             "Sales Order: goes through delivery (stock) and is invoiced "
             "through the normal sales flow.",
    )
    journal_id = fields.Many2one(
        "account.journal", string="Sales Journal",
        domain="[('type', '=', 'sale'), ('company_id', '=', company_id)]",
        check_company=True,
    )
    tax_id = fields.Many2one(
        "account.tax", string="Sales Tax (PPN)",
        domain="[('type_tax_use', '=', 'sale'), ('company_id', '=', company_id)]",
        check_company=True,
        help="Tax applied on every line. Prices in Odoo are excl. tax; the "
             "faktur price (HRG.KRT + PPN) already includes it.",
    )
    analytic_distribution = fields.Json(
        "Analytic Distribution",
        help="Optional analytic tag per principal, e.g. to report Walls sales "
             "separately.",
    )
    sales_team_id = fields.Many2one("crm.team", string="Sales Team")

    # --- automation -----------------------------------------------------
    auto_create = fields.Boolean(
        "Create documents automatically", default=True,
        help="After upload, create the invoice / sales order immediately for "
             "every faktur that passes all checks.",
    )
    auto_post = fields.Boolean(
        "Post / confirm automatically", default=False,
        help="Post invoices (or confirm sales orders) right after creation. "
             "Only fakturs whose totals match the PDF are ever posted.",
    )
    create_missing_partner = fields.Boolean(
        "Create missing customers", default=True,
        help="Customers are matched on Reference = outlet code from the "
             "faktur (e.g. 00410995). If none is found, create one.",
    )

    # --- parsing / checks ----------------------------------------------
    date_format = fields.Char(
        default="%d/%m/%Y", required=True,
        help="Python date format of TGL Faktur / TGL Jtempo.",
    )
    tolerance = fields.Float(
        "Amount Tolerance", default=5.0,
        help="Maximum difference (in company currency) allowed between Odoo's "
             "computed DPP / total and the amounts printed on the PDF.",
    )
    price_source = fields.Selection(
        [("product", "Odoo product price"),
         ("pdf", "PDF price (HRG.KRT + PPN ÷ tax ÷ pcs)")],
        default="product", required=True,
        help="Product price is the recommended option: the PDF price is "
             "rounded and only used to check.",
    )

    faktur_count = fields.Integer(compute="_compute_faktur_count")

    @api.depends()
    def _compute_faktur_count(self):
        data = self.env["faktur.import"]._read_group(
            [("source_id", "in", self.ids)], ["source_id"], ["__count"])
        counts = {src.id: c for src, c in data}
        for rec in self:
            rec.faktur_count = counts.get(rec.id, 0)

    def action_view_fakturs(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "nam_faktur_import.action_faktur_import")
        action["domain"] = [("source_id", "=", self.id)]
        action["context"] = {"default_source_id": self.id}
        return action

    def _get_tax(self):
        self.ensure_one()
        if self.tax_id:
            return self.tax_id
        return self.env["account.tax"].search([
            ("type_tax_use", "=", "sale"),
            ("amount_type", "=", "percent"),
            ("amount", "=", 11.0),
            ("price_include", "=", False),
            ("company_id", "=", self.company_id.id),
        ], limit=1) or self.company_id.account_sale_tax_id
