from odoo import _, fields, models
from odoo.exceptions import UserError

from ..parsers import binary, pdf_text, walls_dms

PARSERS = {
    "walls_dms": walls_dms.parse_text,
}


class FakturUploadWizard(models.TransientModel):
    _name = "faktur.upload.wizard"
    _description = "Upload Distributor Faktur PDFs"

    source_id = fields.Many2one(
        "faktur.source", required=True,
        default=lambda self: self.env["faktur.source"].search(
            [("company_id", "=", self.env.company.id)], limit=1),
        domain=lambda self: [("company_id", "in", self.env.companies.ids)],
    )
    attachment_ids = fields.Many2many(
        "ir.attachment", string="Faktur PDFs", required=True)
    result = fields.Text(readonly=True)

    def action_import(self):
        self.ensure_one()
        if not self.attachment_ids:
            raise UserError(_("Please add at least one PDF."))
        parse = PARSERS[self.source_id.parser]
        Faktur = self.env["faktur.import"]
        created = Faktur.browse()
        report = []
        for att in self.attachment_ids:
            data = binary.to_bytes(att.raw)
            try:
                text, engine = pdf_text.extract_text(data)
            except ValueError as e:
                report.append(_("%(f)s: %(e)s", f=att.name, e=e))
                continue
            parsed = parse(text)
            if not parsed:
                report.append(_("%s: no faktur found in this file.", att.name))
                continue
            recs, skipped = Faktur._create_from_parsed(self.source_id, parsed, att)
            created |= recs
            if recs:
                # keep the PDF for audit, attached to the first faktur it contains
                att.write({"res_model": "faktur.import", "res_id": recs[0].id})
            report.append(_(
                "%(f)s: %(n)s faktur(s) read (%(e)s), %(c)s new, %(s)s duplicate%(d)s.",
                f=att.name, n=len(parsed), e=engine, c=len(recs), s=len(skipped),
                d=(" (" + ", ".join(skipped) + ")") if skipped else ""))

        created._auto_process()

        if not created:
            raise UserError("\n".join(report) or _("Nothing imported."))
        for rec in created:
            rec.message_post(body=_("Uploaded by %s.", self.env.user.name))
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "nam_faktur_import.action_faktur_import")
        action["domain"] = [("id", "in", created.ids)]
        action["context"] = {"search_default_group_state": 1}
        action["help"] = "<p>%s</p>" % "<br/>".join(report)
        return action
