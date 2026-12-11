from odoo import _, api, fields, models
from odoo.exceptions import UserError


class IsmResultSend(models.TransientModel):
    _name = 'ism.result.send'
    _description = 'Send Results to Guardians'

    result_ids = fields.Many2many('ism.exam.result', string='Results', required=True)
    send_email = fields.Boolean(string='E-mail with PDF Mark Sheet', default=True)
    send_whatsapp = fields.Boolean(string='WhatsApp', default=True)
    only_unsent = fields.Boolean(string='Skip Already Sent', default=True)
    whatsapp_mode = fields.Selection([('link', 'Click-to-chat'), ('cloud', 'Cloud API')],
                                     compute='_compute_info')
    result_count = fields.Integer(compute='_compute_info')
    no_contact_count = fields.Integer(compute='_compute_info', string='Without Guardian Contact')

    @api.depends('result_ids')
    def _compute_info(self):
        mode = self.env['ism.whatsapp.message']._get_mode()
        for rec in self:
            rec.whatsapp_mode = mode
            rec.result_count = len(rec.result_ids)
            rec.no_contact_count = len(rec.result_ids.filtered(
                lambda r: not any(g.email or g._whatsapp_number() for g in r.student_id._guardians_to_notify())))

    def action_send(self):
        self.ensure_one()
        if not (self.send_email or self.send_whatsapp):
            raise UserError(_('Choose e-mail, WhatsApp or both.'))
        results = self.result_ids
        if self.only_unsent:
            results = results.filtered(lambda r: (self.send_email and not r.email_sent)
                                       or (self.send_whatsapp and not r.whatsapp_sent))
        if not results:
            raise UserError(_('Every selected result was already sent.'))
        messages = results._send(email=self.send_email, whatsapp=self.send_whatsapp)
        emailed = len(results.filtered('email_sent'))
        return self.env['ism.student']._notification_or_outbox(
            messages, _('%(n)s result(s) processed, %(m)s e-mailed.', n=len(results), m=emailed))
