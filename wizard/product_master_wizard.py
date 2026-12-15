from odoo import _, fields, models
from odoo.exceptions import UserError

from ..parsers import binary, xlsx_reader

# header text (lowercase) -> internal key
HEADERS = {
    "sku": "sku",
    "description": "name",
    "pc/cs": "pcs",
    "ean / barcode": "ean",
    "large": "case_price",
}


def _num(val):
    try:
        return float(str(val).replace(",", "")) if val not in (None, "") else 0.0
    except ValueError:
        return 0.0


class ProductMasterWizard(models.TransientModel):
    _name = "faktur.product.master.wizard"
    _description = "Import Principal Product Master"

    file = fields.Binary(required=True)
    filename = fields.Char()
    categ_id = fields.Many2one(
        "product.category", string="Category for new products")
    create_missing = fields.Boolean("Create missing products", default=True)
    update_prices = fields.Boolean(
        "Update sales prices", default=True,
        help="Set Sales Price = Large ÷ PC/CS (price per piece, excl. tax).")
    update_names = fields.Boolean("Update product names", default=False)
    set_barcode = fields.Boolean(
        "Set barcode when empty", default=True,
        help="Uses the EAN product barcode. Skipped if another product "
             "already has that barcode.")
    active_only = fields.Boolean("Only ACTIVE SKUs", default=True)
    result = fields.Text(readonly=True)

    def _locate_columns(self, rows):
        """Find the columns by header text in the first rows."""
        cols, status_col = {}, None
        header_end = 0
        for r_idx, row in enumerate(rows[:6]):
            for c_idx, cell in enumerate(row):
                key = HEADERS.get((cell or "").strip().lower())
                if key and key not in cols:
                    cols[key] = c_idx
                    header_end = max(header_end, r_idx)
                if (cell or "").strip().lower() == "status":
                    status_col = c_idx
        missing = {"sku", "pcs", "case_price"} - set(cols)
        if missing:
            raise UserError(_("Columns not found in the Excel: %s",
                              ", ".join(sorted(missing))))
        return cols, status_col, header_end + 1

    def action_import(self):
        self.ensure_one()
        try:
            rows = xlsx_reader.read_rows(binary.to_bytes(self.file))
        except Exception as e:  # noqa: BLE001
            raise UserError(_("Cannot read the Excel file: %s", e)) from e
        cols, status_col, start = self._locate_columns(rows)

        Product = self.env["product.template"].with_context(active_test=False)
        created = updated = skipped = barcode_skipped = 0
        for row in rows[start:]:
            get = lambda k: row[cols[k]] if k in cols and cols[k] < len(row) else ""  # noqa: E731
            sku = (get("sku") or "").strip()
            if not sku:
                continue
            if self.active_only and status_col is not None and status_col < len(row) \
                    and row[status_col] and row[status_col].strip().upper() != "ACTIVE":
                skipped += 1
                continue
            pcs = int(round(_num(get("pcs"))))
            case_price = round(_num(get("case_price")), 2)
            name = (get("name") or sku).strip()

            vals = {"faktur_pcs_per_case": pcs, "faktur_case_price": case_price}
            if self.update_prices and pcs and case_price:
                vals["list_price"] = case_price / pcs

            tmpl = Product.search([("default_code", "=", sku)], limit=1)
            if not tmpl:
                if not self.create_missing:
                    skipped += 1
                    continue
                vals.update({
                    "name": name,
                    "default_code": sku,
                    "sale_ok": True,
                    "type": "consu",
                })
                if "is_storable" in Product._fields:
                    vals["is_storable"] = True
                if self.categ_id:
                    vals["categ_id"] = self.categ_id.id
                tmpl = Product.create(vals)
                created += 1
            else:
                if self.update_names:
                    vals["name"] = name
                tmpl.write(vals)
                updated += 1

            ean = (get("ean") or "").strip()
            if self.set_barcode and ean and not tmpl.barcode:
                if not self.env["product.product"].with_context(active_test=False) \
                        .search_count([("barcode", "=", ean)]):
                    tmpl.barcode = ean
                else:
                    barcode_skipped += 1

        self.result = _(
            "Created: %(c)s\nUpdated: %(u)s\nSkipped: %(s)s",
            c=created, u=updated, s=skipped)
        if barcode_skipped:
            self.result += "\n" + _(
                "Barcode not set on %s product(s): the same EAN is already used "
                "by another SKU.", barcode_skipped)
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
