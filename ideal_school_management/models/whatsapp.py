import base64
import logging
from urllib.parse import quote

import requests

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .school_config import normalize_bd_mobile

_logger = logging.getLogger(__name__)

GRAPH_URL = 'https://graph.facebook.com'


class IsmWhatsappMessage(models.Model):
    _name = 'ism.whatsapp.message'
    _description = 'WhatsApp Message'
    _order = 'create_date desc, id desc'
    _rec_name = 'recipient'

    recipient = fields.Char(required=True)
    guardian_id = fields.Many2one('ism.guardian', string='Guardian', index=True)
    student_id = fields.Many2one('ism.student', string='Student', index=True)
    number = fields.Char(string='WhatsApp Number', required=True)
    number_international = fields.Char(compute='_compute_number_international', store=True)
    body = fields.Text(required=True)
    attachment_id = fields.Many2one('ir.attachment', string='Attachment', ondelete='set null')
    purpose = fields.Selection([
        ('result', 'Result'),
        ('attendance', 'Absent Alert'),
        ('fee', 'Fee'),
        ('meeting', 'Meeting'),
        ('homework', 'Homework'),
        ('admission', 'Admission'),
        ('certificate', 'Certificate'),
        ('notice', 'Notice'),
        ('leave', 'Leave'),
        ('other', 'Other'),
    ], default='other', required=True)
    mode = fields.Selection([('link', 'Click-to-chat'), ('cloud', 'Cloud API')], required=True, default='link')
    state = fields.Selection([
        ('pending', 'To Send'),
        ('opened', 'Opened in WhatsApp'),
        ('sent', 'Sent'),
        ('failed', 'Failed'),
        ('cancel', 'Cancelled'),
    ], default='pending', required=True, index=True)
    wa_link = fields.Char(string='WhatsApp Link', compute='_compute_wa_link')
    res_model = fields.Char(string='Related Model')
    res_id = fields.Many2oneReference(string='Related Record', model_field='res_model')
    provider_message_id = fields.Char(readonly=True)
    sent_date = fields.Datetime(readonly=True)
    error = fields.Text(readonly=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.depends('number')
    def _compute_number_international(self):
        for rec in self:
            rec.number_international = normalize_bd_mobile(rec.number) or ''.join(
                c for c in rec.number or '' if c.isdigit())

    @api.depends('number_international', 'body')
    def _compute_wa_link(self):
        for rec in self:
            rec.wa_link = 'https://wa.me/%s?text=%s' % (rec.number_international, quote(rec.body or '')) \
                if rec.number_international else False

    # ------------------------------------------------------------------
    # Queue API
    # ------------------------------------------------------------------
    @api.model
    def _get_mode(self):
        ICP = self.env['ir.config_parameter'].sudo()
        mode = ICP.get_param('ideal_school_management.whatsapp_mode') or 'link'
        if mode == 'cloud' and not (ICP.get_param('ideal_school_management.whatsapp_token')
                                    and ICP.get_param('ideal_school_management.whatsapp_phone_id')):
            return 'link'
        return mode

    @api.model
    def _queue(self, vals_list, send=True):
        """Create messages (one dict per recipient) and send them right away in Cloud API mode."""
        mode = self._get_mode()
        vals_list = [dict(v, mode=mode) for v in vals_list if v.get('number')]
        messages = self.sudo().create(vals_list) if vals_list else self.browse()
        if send and mode == 'cloud':
            messages._cloud_send()
        return messages

    def action_open_link(self):
        """Open the prefilled chat in WhatsApp (Web / app); the user presses Send there."""
        self.ensure_one()
        if not self.wa_link:
            raise UserError(_('%s has no valid WhatsApp number.', self.recipient))
        if self.state == 'pending':
            self.write({'state': 'opened', 'sent_date': fields.Datetime.now()})
        return {'type': 'ir.actions.act_url', 'url': self.wa_link, 'target': 'new'}

    def action_send_now(self):
        cloud = self.filtered(lambda m: m.state in ('pending', 'failed'))
        if self._get_mode() != 'cloud':
            raise UserError(_('Automatic sending needs the WhatsApp Cloud API in School settings. '
                              'Use "Open in WhatsApp" for click-to-chat messages.'))
        cloud.write({'mode': 'cloud'})
        cloud._cloud_send()
        return True

    def action_cancel(self):
        self.filtered(lambda m: m.state in ('pending', 'failed')).write({'state': 'cancel'})

    def action_retry(self):
        self.filtered(lambda m: m.state in ('failed', 'cancel')).write({'state': 'pending', 'error': False})

    def action_open_record(self):
        self.ensure_one()
        if not (self.res_model and self.res_id):
            return False
        return {'type': 'ir.actions.act_window', 'res_model': self.res_model, 'res_id': self.res_id,
                'view_mode': 'form', 'target': 'current'}

    # ------------------------------------------------------------------
    # WhatsApp Cloud API
    # ------------------------------------------------------------------
    @staticmethod
    def _one_line(text):
        # Template parameters may not contain new lines, tabs or more than 4 consecutive spaces.
        return ' | '.join(line.strip() for line in (text or '').splitlines() if line.strip())[:1000]

    def _cloud_post(self, url, headers, **kwargs):
        response = requests.post(url, headers=headers, timeout=30, **kwargs)
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400 or 'error' in data:
            error = data.get('error') or {}
            raise UserError(error.get('error_user_msg') or error.get('message') or response.text[:300])
        return data

    def _cloud_send(self):
        ICP = self.env['ir.config_parameter'].sudo()
        token = ICP.get_param('ideal_school_management.whatsapp_token')
        phone_id = ICP.get_param('ideal_school_management.whatsapp_phone_id')
        version = ICP.get_param('ideal_school_management.whatsapp_api_version') or 'v21.0'
        template = ICP.get_param('ideal_school_management.whatsapp_template')
        lang = ICP.get_param('ideal_school_management.whatsapp_template_lang') or 'en'
        template_document = ICP.get_param('ideal_school_management.whatsapp_template_document')
        if not (token and phone_id):
            raise UserError(_('Set the WhatsApp Cloud API token and phone number ID in School settings.'))
        base = '%s/%s/%s' % (GRAPH_URL, version, phone_id)
        headers = {'Authorization': 'Bearer %s' % token}
        for msg in self.sudo():
            if not msg.number_international:
                msg.write({'state': 'failed', 'error': _('Invalid WhatsApp number.')})
                continue
            try:
                media_id = False
                att = msg.attachment_id
                if att and (not template or template_document):
                    upload = msg._cloud_post(
                        base + '/media', headers,
                        data={'messaging_product': 'whatsapp', 'type': att.mimetype or 'application/pdf'},
                        files={'file': (att.name, base64.b64decode(att.datas or b''),
                                        att.mimetype or 'application/pdf')})
                    media_id = upload.get('id')
                if template:
                    components = []
                    if media_id:
                        components.append({'type': 'header', 'parameters': [
                            {'type': 'document', 'document': {'id': media_id, 'filename': att.name}}]})
                    components.append({'type': 'body', 'parameters': [
                        {'type': 'text', 'text': self._one_line(msg.body)}]})
                    payload = {'messaging_product': 'whatsapp', 'to': msg.number_international, 'type': 'template',
                               'template': {'name': template, 'language': {'code': lang},
                                            'components': components}}
                elif media_id:
                    payload = {'messaging_product': 'whatsapp', 'to': msg.number_international, 'type': 'document',
                               'document': {'id': media_id, 'filename': att.name, 'caption': msg.body[:1024]}}
                else:
                    payload = {'messaging_product': 'whatsapp', 'to': msg.number_international, 'type': 'text',
                               'text': {'preview_url': True, 'body': msg.body[:4096]}}
                data = msg._cloud_post(base + '/messages', headers, json=payload)
                msg.write({
                    'state': 'sent', 'error': False, 'sent_date': fields.Datetime.now(),
                    'provider_message_id': (data.get('messages') or [{}])[0].get('id'),
                })
            except (requests.RequestException, UserError, ValueError) as e:
                _logger.warning('WhatsApp message %s to %s failed: %s', msg.id, msg.number_international, e)
                msg.write({'state': 'failed', 'error': str(e)[:1000]})
        return True

    @api.model
    def _action_outbox(self, messages):
        """Window action listing these messages (used after queueing click-to-chat messages)."""
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_whatsapp_message')
        action['domain'] = [('id', 'in', messages.ids)]
        action['context'] = {}
        return action
