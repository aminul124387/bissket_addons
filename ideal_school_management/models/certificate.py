import base64
import re
import uuid

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .school_config import GROUPS, RELIGIONS

PLACEHOLDER_RE = re.compile(r'\{([A-Za-z_]+)\}')
PLACEHOLDER_HELP = (
    '{student_name} {student_name_bn} {father_name} {mother_name} {student_id} {roll} {class} {section} '
    '{group} {session} {date_of_birth} {gender} {he_she} {He_She} {his_her} {His_Her} {him_her} {religion} {address} '
    '{admission_date} {issue_date} {exam} {gpa} {grade} {board_registration_no} {school} {eiin} {board} '
    '{head_name} {head_title}'
)


class IsmCertificateType(models.Model):
    _name = 'ism.certificate.type'
    _description = 'Certificate Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    name_bn = fields.Char(string='Name (Bangla)')
    code = fields.Char(required=True, help='Used in serial numbers, e.g. TC, TEST, CHAR')
    sequence = fields.Integer(default=10)
    title = fields.Char(string='Printed Title', required=True, translate=True)
    class_ids = fields.Many2many('ism.class', 'ism_certificate_type_class_rel', 'type_id', 'class_id',
                                 string='Classes', help='Classes that issue this certificate. Empty = all classes.')
    body = fields.Html(required=True, sanitize_attributes=False,
                       help='Certificate text. Placeholders: ' + PLACEHOLDER_HELP)
    needs_exam = fields.Boolean(string='Needs Exam Result',
                                help='Ask for an exam and print its GPA / grade (e.g. testimonial).')
    require_no_due = fields.Boolean(string='Block If Fees Due',
                                    help='Refuse to issue while the student has unpaid fees (e.g. TC).')
    on_issue = fields.Selection([
        ('none', 'Nothing'),
        ('transferred', 'Mark Student as Transferred'),
        ('passed_out', 'Mark Student as Passed Out'),
    ], string='When Issued', default='none', required=True)
    fee_type_id = fields.Many2one('ism.fee.type', string='Certificate Fee',
                                  domain=[('category', '=', 'certificate')])
    portal_request = fields.Boolean(string='Parents Can Request', default=True)
    orientation = fields.Selection([('landscape', 'Landscape'), ('portrait', 'Portrait')], default='landscape',
                                   required=True)
    border_color = fields.Char(default='#0A3D62')
    sequence_id = fields.Many2one('ir.sequence', string='Serial Sequence', readonly=True, copy=False)
    certificate_count = fields.Integer(compute='_compute_certificate_count')
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint('UNIQUE(code)', 'Certificate code must be unique.')

    def _compute_certificate_count(self):
        data = self.env['ism.certificate']._read_group([('type_id', 'in', self.ids)], ['type_id'], ['__count'])
        counts = {t.id: n for t, n in data}
        for rec in self:
            rec.certificate_count = counts.get(rec.id, 0)

    def _get_sequence(self):
        self.ensure_one()
        if not self.sequence_id:
            self.sudo().sequence_id = self.env['ir.sequence'].sudo().create({
                'name': _('Certificate %s', self.name),
                'code': 'ism.certificate.%s' % self.code.lower(),
                'prefix': '%s/%%(year)s/' % self.code.upper(),
                'padding': 4,
                'company_id': False,
            })
        return self.sequence_id

    def _allowed_for(self, student):
        self.ensure_one()
        return not self.class_ids or student.class_id in self.class_ids


class IsmCertificate(models.Model):
    _name = 'ism.certificate'
    _description = 'Certificate'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'issue_date desc, id desc'

    name = fields.Char(string='Serial No.', readonly=True, copy=False, default='New', index=True)
    type_id = fields.Many2one('ism.certificate.type', string='Certificate', required=True, tracking=True)
    student_id = fields.Many2one('ism.student', string='Student', required=True, index=True, tracking=True)
    class_id = fields.Many2one('ism.class', string='Class', compute='_compute_placement', store=True, readonly=False)
    section_id = fields.Many2one('ism.section', string='Section', compute='_compute_placement', store=True,
                                 readonly=False)
    academic_year_id = fields.Many2one('ism.academic.year', string='Session', compute='_compute_placement',
                                       store=True, readonly=False)
    needs_exam = fields.Boolean(related='type_id.needs_exam')
    result_id = fields.Many2one('ism.exam.result', string='Exam Result',
                                domain="[('student_id', '=', student_id), ('state', '=', 'published')]")
    issue_date = fields.Date(default=fields.Date.context_today, required=True)
    purpose = fields.Char(help='e.g. Admission to another school, Passport, Scholarship')
    requested_by = fields.Selection([('office', 'School Office'), ('parent', 'Parent Portal')], default='office',
                                    required=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('requested', 'Requested'),
        ('issued', 'Issued'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, tracking=True, index=True)
    body = fields.Html(sanitize_attributes=False, help='Text printed on the certificate (fixed when issued).')
    verification_code = fields.Char(readonly=True, copy=False, index=True)
    verification_url = fields.Char(compute='_compute_verification_url')
    issued_by_id = fields.Many2one('res.users', string='Issued By', readonly=True, copy=False)
    invoice_id = fields.Many2one('account.move', string='Fee Invoice', readonly=True, copy=False)
    remarks = fields.Text()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    _verification_code_uniq = models.Constraint('UNIQUE(verification_code)', 'Verification code must be unique.')

    @api.depends('student_id')
    def _compute_placement(self):
        for rec in self:
            rec.class_id = rec.student_id.class_id
            rec.section_id = rec.student_id.section_id
            rec.academic_year_id = rec.student_id.academic_year_id

    def _compute_verification_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '')
        for rec in self:
            rec.verification_url = '%s/school/certificate/verify/%s' % (base, rec.verification_code) \
                if rec.verification_code else False

    @api.depends('name', 'type_id', 'student_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s (%s)' % (rec.name, rec.type_id.name or '', rec.student_id.name or '')

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _placeholder_values(self):
        self.ensure_one()
        s = self.student_id
        company = self.company_id
        female = s.gender == 'female'
        result = self.result_id
        address = ', '.join(p for p in [s.present_address, s.post_office, s.upazila, s.district] if p)
        fmt = lambda d: d.strftime('%d %B %Y') if d else ''  # noqa: E731
        return {
            'student_name': s.name, 'student_name_bn': s.name_bn or s.name,
            'father_name': s.father_name or '', 'mother_name': s.mother_name or '',
            'student_id': s.student_code, 'roll': s.roll_no or '',
            'class': self.class_id.name or '', 'section': self.section_id.name or '',
            'group': dict(GROUPS).get(s.group, ''), 'session': self.academic_year_id.name or '',
            'date_of_birth': fmt(s.date_of_birth), 'gender': dict(s._fields['gender'].selection).get(s.gender, ''),
            'he_she': _('she') if female else _('he'), 'his_her': _('her') if female else _('his'),
            'him_her': _('her') if female else _('him'),
            'He_She': _('She') if female else _('He'), 'His_Her': _('Her') if female else _('His'),
            'religion': dict(RELIGIONS).get(s.religion, ''), 'address': address,
            'admission_date': fmt(s.admission_date), 'issue_date': fmt(self.issue_date),
            'exam': result.exam_id.name or '', 'gpa': ('%.2f' % result.gpa) if result else '',
            'grade': result.grade_id.name or '', 'board_registration_no': s.board_registration_no or '',
            'school': company.name or '', 'eiin': company.ism_eiin or '',
            'board': dict(company._fields['ism_board'].selection).get(company.ism_board, ''),
            'head_name': company.ism_head_name or '', 'head_title': company.ism_head_title or '',
        }

    def _render_body(self):
        self.ensure_one()
        values = self._placeholder_values()
        template = str(self.type_id.body or '')
        rendered = PLACEHOLDER_RE.sub(
            lambda m: str(escape(values[m.group(1)])) if m.group(1) in values else m.group(0), template)
        return Markup(rendered)

    def _qr_data_uri(self):
        self.ensure_one()
        if not self.verification_url:
            return False
        png = self.env['ir.actions.report'].barcode('QR', self.verification_url, width=180, height=180)
        return 'data:image/png;base64,%s' % base64.b64encode(png).decode()

    def action_refresh_text(self):
        for rec in self.filtered(lambda c: c.state != 'issued'):
            rec.body = rec._render_body()

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records.filtered(lambda c: not c.body):
            rec.body = rec._render_body()
        return records

    def action_request(self):
        self.filtered(lambda c: c.state == 'draft').write({'state': 'requested'})

    def action_issue(self):
        for rec in self:
            if rec.state not in ('draft', 'requested'):
                raise UserError(_('%s is already issued or cancelled.', rec.display_name))
            student = rec.student_id
            if not rec.type_id._allowed_for(student):
                raise UserError(_('%(cert)s is not issued for %(klass)s.', cert=rec.type_id.name,
                                  klass=student.class_id.name))
            if rec.type_id.needs_exam and not rec.result_id:
                raise UserError(_('Select the exam result of %s for this certificate.', student.name))
            if rec.type_id.require_no_due:
                due = student._fee_due_sudo()
                if due > 0:
                    raise UserError(_('%(student)s has %(amount)s unpaid fees. Clear the dues before issuing '
                                      'a %(cert)s.', student=student.name,
                                      amount='%s %s' % (rec.company_id.currency_id.symbol, '{:,.2f}'.format(due)),
                                      cert=rec.type_id.name))
            if rec.type_id.fee_type_id and not rec.invoice_id:
                rec.invoice_id = student._create_fee_invoice(
                    [(rec.type_id.fee_type_id, rec.type_id.fee_type_id._get_amount(student=student))], 'certificate')
            rec.write({
                'name': rec.type_id._get_sequence().next_by_id() if rec.name in (False, 'New') else rec.name,
                'verification_code': rec.verification_code or uuid.uuid4().hex[:12].upper(),
                'issued_by_id': self.env.uid,
                'state': 'issued',
            })
            rec.body = rec._render_body()
            if rec.type_id.on_issue != 'none' and student.state == 'active':
                student.state = rec.type_id.on_issue
                student.message_post(body=_('%(cert)s %(serial)s issued.', cert=rec.type_id.name, serial=rec.name))
        return True

    def action_cancel(self):
        self.write({'state': 'cancel'})

    def action_draft(self):
        self.filtered(lambda c: c.state == 'cancel').write({'state': 'draft'})

    def action_print(self):
        issued = self.filtered(lambda c: c.state == 'issued')
        if not issued:
            raise UserError(_('Issue the certificate before printing it.'))
        return self.env.ref('ideal_school_management.action_report_certificate').report_action(issued)
