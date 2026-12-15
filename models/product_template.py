from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    faktur_pcs_per_case = fields.Integer(
        string="Pcs per Case",
        help="Pieces in one karton (PC/CS). Used to convert KRT.LSN.SAT "
             "quantities from distributor fakturs into pieces.",
    )
    faktur_case_price = fields.Float(
        string="Case Price (excl. tax)",
        digits="Product Price",
        help="Price of one karton before PPN, from the principal's product "
             "master (column 'Large').",
    )
