import json
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SchoolCommon


class FakeResponse:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data
        self.text = json.dumps(data)

    def json(self):
        return self._data


@tagged('post_install', '-at_install')
class TestWhatsapp(SchoolCommon):

    def _set_cloud(self, template=''):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('ideal_school_management.whatsapp_mode', 'cloud')
        ICP.set_param('ideal_school_management.whatsapp_token', 'TEST-TOKEN')
        ICP.set_param('ideal_school_management.whatsapp_phone_id', '123456')
        ICP.set_param('ideal_school_management.whatsapp_template', template)

    def test_click_to_chat_link(self):
        msg = self.env['ism.whatsapp.message']._queue([{
            'recipient': 'Guardian 0', 'number': '01713000000', 'body': 'Hello & welcome', 'purpose': 'other'}])
        self.assertEqual(msg.mode, 'link')
        self.assertEqual(msg.number_international, '8801713000000')
        self.assertEqual(msg.wa_link, 'https://wa.me/8801713000000?text=Hello%20%26%20welcome')
        action = msg.action_open_link()
        self.assertEqual(action['url'], msg.wa_link)
        self.assertEqual(msg.state, 'opened')
        with self.assertRaises(UserError):
            msg.action_send_now()  # no Cloud API configured

    def test_cloud_mode_needs_credentials(self):
        self.env['ir.config_parameter'].sudo().set_param('ideal_school_management.whatsapp_mode', 'cloud')
        self.assertEqual(self.env['ism.whatsapp.message']._get_mode(), 'link')

    def test_cloud_text_message(self):
        self._set_cloud()
        calls = []

        def fake_post(url, headers=None, timeout=None, **kwargs):
            calls.append((url, headers, kwargs))
            return FakeResponse(200, {'messages': [{'id': 'wamid.TEST1'}]})

        with patch('odoo.addons.ideal_school_management.models.whatsapp.requests.post', side_effect=fake_post):
            msg = self.env['ism.whatsapp.message']._queue([{
                'recipient': 'Guardian 0', 'number': '01713000000', 'body': 'Absent today', 'purpose': 'attendance'}])
        self.assertEqual(msg.state, 'sent')
        self.assertEqual(msg.provider_message_id, 'wamid.TEST1')
        url, headers, kwargs = calls[0]
        self.assertEqual(url, 'https://graph.facebook.com/v21.0/123456/messages')
        self.assertEqual(headers['Authorization'], 'Bearer TEST-TOKEN')
        self.assertEqual(kwargs['json']['to'], '8801713000000')
        self.assertEqual(kwargs['json']['text']['body'], 'Absent today')

    def test_cloud_template_with_document_and_failure(self):
        self._set_cloud(template='school_notice')
        self.env['ir.config_parameter'].sudo().set_param('ideal_school_management.whatsapp_template_document', 'True')
        attachment = self.env['ir.attachment'].create({'name': 'a.pdf', 'raw': b'%PDF-1.4 test', 'mimetype': 'application/pdf'})
        calls = []

        def fake_post(url, headers=None, timeout=None, **kwargs):
            calls.append((url, kwargs))
            if url.endswith('/media'):
                return FakeResponse(200, {'id': 'MEDIA1'})
            return FakeResponse(200, {'messages': [{'id': 'wamid.T2'}]})

        with patch('odoo.addons.ideal_school_management.models.whatsapp.requests.post', side_effect=fake_post):
            msg = self.env['ism.whatsapp.message']._queue([{
                'recipient': 'Guardian 0', 'number': '01713000000', 'body': 'Line one\nLine two',
                'attachment_id': attachment.id, 'purpose': 'result'}])
        self.assertEqual(msg.state, 'sent')
        payload = calls[1][1]['json']
        self.assertEqual(payload['type'], 'template')
        self.assertEqual(payload['template']['name'], 'school_notice')
        header, body = payload['template']['components']
        self.assertEqual(header['parameters'][0]['document']['id'], 'MEDIA1')
        self.assertEqual(body['parameters'][0]['text'], 'Line one | Line two')

        def failing_post(url, headers=None, timeout=None, **kwargs):
            return FakeResponse(400, {'error': {'message': 'Recipient not in allowed list'}})

        with patch('odoo.addons.ideal_school_management.models.whatsapp.requests.post', side_effect=failing_post):
            bad = self.env['ism.whatsapp.message']._queue([{
                'recipient': 'Guardian 1', 'number': '01713000001', 'body': 'Hi', 'purpose': 'other'}])
        self.assertEqual(bad.state, 'failed')
        self.assertIn('allowed list', bad.error)
        bad.action_retry()
        self.assertEqual(bad.state, 'pending')

    def test_results_in_cloud_mode_send_pdf(self):
        self._set_cloud()
        exam = self.env['ism.exam'].create({
            'name': 'Cloud Exam', 'exam_type_id': self.env.ref('ideal_school_management.exam_type_monthly').id,
            'month': '4', 'class_ids': [(6, 0, self.class_6.ids)], 'date_start': self.today, 'date_end': self.today,
        })
        exam.action_schedule()
        for line in exam.result_ids.line_ids:
            if line.has_parts:
                line.write({'cq_marks': line.cq_full * 0.8, 'mcq_marks': line.mcq_full * 0.8,
                            'practical_marks': line.practical_full * 0.8})
            else:
                line.marks = line.full_marks * 0.8
        exam.action_publish()
        uploads = []

        def fake_post(url, headers=None, timeout=None, **kwargs):
            if url.endswith('/media'):
                uploads.append(kwargs['files']['file'][0])
                return FakeResponse(200, {'id': 'M%s' % len(uploads)})
            return FakeResponse(200, {'messages': [{'id': 'wamid.R'}]})

        with patch('odoo.addons.ideal_school_management.models.whatsapp.requests.post', side_effect=fake_post):
            messages = exam.result_ids[:1]._send(email=False, whatsapp=True)
        self.assertEqual(messages.state, 'sent')
        self.assertTrue(uploads and uploads[0].startswith('Marksheet-'))
