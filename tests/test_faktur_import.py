from odoo.tests import TransactionCase, tagged

from ..parsers import walls_dms

SAMPLE = """\
                                                                     Hal: 1/1
CV. CONTOH DISTRIBUTOR                                     1/5/2026 9:00:00 AM /ADMIN01
Salesman  :      01-BUDI                 00999001/TOKO CONTOH-01          No. Faktur   :       99000000001
                                         JL. CONTOH NO. 1                 TGL Faktur   :       15/01/2026
Vehicle No:      DH 1234 AA                                               TGL Jtempo   :       15/01/2026
Driver Name:     ANDI                    FAKTUR ( Cetak Ulang )           Cara Bayar   :       TUNAI
PCODE    Nama Barang                          HRG.KRT + PPN  KRT.LSN.SAT   Jumlah RP   KET
11111111 TEST ICE CREAM A 48X45ML                   116,310        1.0.0     116,310
22222222 TEST ICE CREAM B 36X55ML                    58,102        0.1.0      19,367
33333333 TEST ICE CREAM C 42X65ML                   237,389        0.0.6      33,913
Total Karton UtUh :1                                 Jumlah RP           169,590
DPP :    152,784                              Special Discount RP :            0
PPN :    16,806                                  Bonus Barang RP :            0
                                              Nilai Setelah PPN RP :     169,590
"""


@tagged("post_install", "-at_install")
class TestFakturImport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.env["account.tax"].create({
            "name": "PPN 11% test", "amount": 11.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": cls.env.company.id,
        })
        cls.source = cls.env["faktur.source"].create({
            "name": "Test Walls", "tax_id": cls.tax.id, "auto_post": True,
        })
        for code, name, pcs, case in (
            ("11111111", "TEST ICE CREAM A 48X45ML", 48, 104784),
            ("22222222", "TEST ICE CREAM B 36X55ML", 36, 52344),
            ("33333333", "TEST ICE CREAM C 42X65ML", 42, 213864),
        ):
            cls.env["product.template"].create({
                "name": name, "default_code": code, "type": "consu",
                "faktur_pcs_per_case": pcs, "faktur_case_price": case,
                "list_price": case / pcs,
            })

    def test_parser(self):
        fk = walls_dms.parse_text(SAMPLE)
        self.assertEqual(len(fk), 1)
        f = fk[0]
        self.assertEqual(f["number"], "99000000001")
        self.assertEqual(f["customer_code"], "00999001")
        self.assertEqual(f["payment_method"], "TUNAI")
        self.assertEqual(len(f["lines"]), 3)
        self.assertEqual((f["lines"][1]["qty_case"], f["lines"][1]["qty_dozen"]), (0, 1))
        self.assertEqual(f["dpp"], 152784)
        self.assertEqual(f["total"], 169590)

    def test_full_flow_invoice(self):
        parsed = walls_dms.parse_text(SAMPLE)
        recs, skipped = self.env["faktur.import"]._create_from_parsed(self.source, parsed)
        self.assertEqual(len(recs), 1)
        rec = recs
        self.assertEqual(rec.state, "ready", rec.issues)
        self.assertEqual(rec.partner_id.ref, "00999001")  # auto-created
        self.assertEqual(rec.line_ids.mapped("quantity"), [48, 12, 6])
        recs._auto_process()
        self.assertEqual(rec.state, "done")
        self.assertEqual(rec.move_id.state, "posted")
        self.assertAlmostEqual(rec.move_id.amount_untaxed, 152784, delta=1)
        self.assertAlmostEqual(rec.move_id.amount_total, 169590, delta=1)

        # same faktur again is skipped
        recs2, skipped2 = self.env["faktur.import"]._create_from_parsed(self.source, parsed)
        self.assertFalse(recs2)
        self.assertEqual(skipped2, ["99000000001"])

    def test_missing_product_blocks(self):
        parsed = walls_dms.parse_text(SAMPLE.replace("11111111", "44444444"))
        recs, _ = self.env["faktur.import"]._create_from_parsed(self.source, parsed)
        self.assertEqual(recs.state, "draft")
        self.assertIn("44444444", recs.issues)

    def test_sale_order_mode(self):
        self.source.document_type = "sale_order"
        parsed = walls_dms.parse_text(SAMPLE)
        recs, _ = self.env["faktur.import"]._create_from_parsed(self.source, parsed)
        recs._auto_process()
        self.assertEqual(recs.sale_order_id.state, "sale")
        self.assertAlmostEqual(recs.sale_order_id.amount_total, 169590, delta=1)
