{
    "name": "NAM Faktur Import (Walls DMS)",
    "version": "20.0.1.0.0",
    "summary": "Import Walls/Unilever DMS faktur PDFs into Odoo invoices or sales orders",
    "description": """
Import distributor faktur PDFs (Walls / Unilever DMS print) into Odoo.

* Upload one or many PDFs; each PDF may contain many fakturs.
* Quantities in KRT.LSN.SAT (karton.lusin.satuan) are converted to pieces.
* Prices come from the Odoo product (loaded from the Product Master Excel),
  not from the PDF; the PDF DPP / PPN / total are used to validate.
* Duplicate protection on faktur number.
* Creates customer invoices (default) or sales orders.
""",
    "author": "PT Allbright Lambda",
    "category": "Accounting/Accounting",
    "license": "LGPL-3",
    "depends": ["account", "sale"],
    "data": [
        "security/ir.access.csv",
        "data/faktur_source_data.xml",
        "views/faktur_source_views.xml",
        "views/faktur_import_views.xml",
        "views/product_views.xml",
        "wizard/faktur_upload_wizard_views.xml",
        "wizard/product_master_wizard_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
}
