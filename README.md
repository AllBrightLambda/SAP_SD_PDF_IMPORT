# NAM Faktur Import (Walls DMS)

Imports faktur PDFs printed from the Walls / Unilever distributor system into
Odoo 20 as customer invoices (default) or sales orders.

## How it works

1. **Upload**: *Accounting → Faktur Import → Upload Faktur PDF*. You can pick
   several PDFs at once, and each PDF may contain many fakturs.
2. **Parse**: the module reads PCODE, KRT.LSN.SAT, outlet code, dates and the
   DPP / PPN / total printed on the PDF.
3. **Match**:
   * customer: `Reference` = outlet code (e.g. `00410995`). It is created
     automatically if missing (configurable).
   * product: `Internal Reference` = PCODE / SKU.
4. **Price**: taken from Odoo (Case Price ÷ Pcs per Case), **not** from the PDF.
   The PDF price (HRG.KRT + PPN) is only used to check, and a difference of
   more than Rp 1 per case is flagged.
5. **Quantity**: `pcs = KRT × Pcs/Case + LSN × 12 + SAT`.
6. **Validate**: Odoo's DPP and total are compared with the PDF, within the
   *Amount Tolerance* set on the source.
7. **Create**: fakturs that pass every check become invoices automatically
   (they are also posted if *Post automatically* is on). Others wait in
   *Imported Fakturs*:
   * **Needs Fixing**: customer or product not found. Fix it, then click *Re-check*.
   * **To Review**: totals differ, or there is a discount / bonus. Review it,
     then click *Create Document* (it stays in draft).
8. **No duplicates**: a faktur number is only imported once per source.

## First-time setup

1. Install the module (it depends on `account` and `sale`).
2. *Faktur Import → Sources → Walls*: set the **Sales Tax** (PPN 11%, excluded),
   the journal, and choose Invoice or Sales Order.
3. *Faktur Import → Import Product Master*: upload the Unilever
   *UID_Product_Master_Report* Excel. It sets for each SKU:
   * Internal Reference = SKU
   * Pcs per Case = PC/CS
   * Case Price = Large (excl. tax)
   * Sales Price = Large ÷ PC/CS
   * Barcode (if empty and not already used)

   If products already exist with a different Internal Reference, set their
   Internal Reference to the SKU first, otherwise duplicates are created.
4. Customers: put the outlet code from the faktur into each customer's
   **Reference** field, or let the module create them.

## Recommended settings

* *Accounting → Settings → Taxes → Rounding Method*: **Round Globally**. The
  faktur says the bill is calculated before rounding.
* *Settings → Technical → Decimal Accuracy → Product Price*: **4**. Some SKUs
  have a per-piece price that is not a whole rupiah (e.g. 244,364 ÷ 24).
* Dates: TGL Faktur is read as `%d/%m/%Y` (the print timestamp on the PDF is
  US format, but TGL Faktur is not). You can change this on the source.

## PDF reading

The module tries, in order: `pypdf` (layout mode) → `pdftotext -layout`
(poppler-utils) → plain PyPDF2. All three were tested on the sample PDF. On
Ubuntu 24.04 servers, `apt install poppler-utils` or `pip install pypdf`
gives the most robust reading.

## Not handled automatically

* Special Discount / Bonus Barang: such fakturs go to *To Review*; add the
  discount on the draft invoice.
* Returns / credit notes.
# SAP_SD_PDF_IMPORT
