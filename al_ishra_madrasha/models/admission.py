from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .madrasha_config import BLOOD_GROUPS, GENDERS
from .student import RESIDENTIAL


class MadrashaAdmission(models.Model):
    _name = 'madrasha.admission'
    _description = 'Admission Application'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'application_date desc, id desc'

    name = fields.Char(string='Application No.', readonly=True, copy=False, default='New')
    application_date = fields.Date(default=fields.Date.context_today, required=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('approved', 'Approved'),
        ('enrolled', 'Enrolled'),
        ('rejected', 'Rejected'),
    ], default='draft', tracking=True, required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')

    # Applicant
    student_name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla / Arabic)')
    image_1920 = fields.Image(max_width=1920, max_height=1920)
    gender = fields.Selection(GENDERS, default='male', required=True)
    date_of_birth = fields.Date()
    blood_group = fields.Selection(BLOOD_GROUPS)
    birth_cert_no = fields.Char(string='Birth Certificate No.')
    previous_institute = fields.Char()
    previous_class = fields.Char()

    # Family
    father_name = fields.Char()
    father_phone = fields.Char()
    father_occupation = fields.Char()
    mother_name = fields.Char()
    mother_phone = fields.Char()
    guardian_name = fields.Char()
    guardian_relation = fields.Char(default='Father')
    guardian_phone = fields.Char(required=True)
    guardian_email = fields.Char()
    present_address = fields.Text()
    permanent_address = fields.Text()

    # Requested placement
    student_type_id = fields.Many2one('madrasha.student.type', string='Student Type', required=True)
    class_id = fields.Many2one('madrasha.class', string='Class', required=True,
                               domain="[('student_type_id', '=', student_type_id)]")
    section_id = fields.Many2one('madrasha.section', string='Section', domain="[('class_id', '=', class_id)]")
    academic_year_id = fields.Many2one('madrasha.academic.year', string='Academic Year',
                                       default=lambda self: self.env['madrasha.academic.year']._get_current())
    residential_status = fields.Selection(RESIDENTIAL, default='non_residential', required=True)
    admission_test_marks = fields.Float()
    interview_note = fields.Text()
    reject_reason = fields.Text()

    # Fee
    fee_type_id = fields.Many2one('madrasha.fee.type', string='Admission Fee',
                                  domain=[('category', '=', 'admission')],
                                  default=lambda self: self.env['madrasha.fee.type'].search(
                                      [('category', '=', 'admission')], limit=1))
    fee_amount = fields.Monetary(compute='_compute_fee_amount', store=True, readonly=False)
    invoice_id = fields.Many2one('account.move', string='Admission Invoice', readonly=True, copy=False)
    invoice_payment_state = fields.Selection(related='invoice_id.payment_state', string='Fee Status')
    student_id = fields.Many2one('madrasha.student', string='Student', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('madrasha.admission') or 'New'
        return super().create(vals_list)

    @api.depends('fee_type_id', 'class_id')
    def _compute_fee_amount(self):
        for rec in self:
            rec.fee_amount = rec.fee_type_id._get_amount(class_id=rec.class_id) if rec.fee_type_id else 0.0

    @api.onchange('student_type_id')
    def _onchange_student_type_id(self):
        if self.class_id.student_type_id != self.student_type_id:
            self.class_id = False

    @api.depends('name', 'student_name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.name, rec.student_name) if rec.student_name else rec.name

    def action_submit(self):
        self.filtered(lambda a: a.state == 'draft').write({'state': 'submitted'})

    def action_approve(self):
        for rec in self:
            if rec.state not in ('draft', 'submitted'):
                raise UserError(_('Only draft or submitted applications can be approved.'))
            if rec.class_id.capacity and rec.class_id.student_count >= rec.class_id.capacity:
                raise UserError(_('Class %s is full (capacity %s).', rec.class_id.name, rec.class_id.capacity))
        self.write({'state': 'approved'})

    def action_reject(self):
        self.write({'state': 'rejected'})

    def action_reset_draft(self):
        self.filtered(lambda a: a.state in ('rejected', 'submitted', 'approved')).write({'state': 'draft'})

    def _student_vals(self):
        self.ensure_one()
        fields_to_copy = [
            'name_bn', 'image_1920', 'gender', 'date_of_birth', 'blood_group', 'birth_cert_no',
            'previous_institute', 'father_name', 'father_phone', 'father_occupation', 'mother_name',
            'mother_phone', 'guardian_name', 'guardian_relation', 'guardian_phone', 'guardian_email',
            'present_address', 'permanent_address', 'residential_status', 'company_id',
        ]
        vals = {f: self[f] for f in fields_to_copy}
        vals['company_id'] = self.company_id.id
        vals.update({
            'name': self.student_name,
            'class_id': self.class_id.id,
            'section_id': self.section_id.id,
            'academic_year_id': self.academic_year_id.id,
            'admission_date': fields.Date.context_today(self),
            'admission_id': self.id,
        })
        return vals

    def action_enroll(self):
        for rec in self:
            if rec.state != 'approved':
                raise UserError(_('Approve the application %s before enrolling.', rec.name))
            student = self.env['madrasha.student'].create(rec._student_vals())
            invoice = self.env['account.move']
            if rec.fee_type_id and rec.fee_amount > 0:
                invoice = student.sudo()._create_fee_invoice([(rec.fee_type_id, rec.fee_amount)], 'admission')
            rec.write({'state': 'enrolled', 'student_id': student.id, 'invoice_id': invoice.id})
            rec.message_post(body=_('Enrolled as student %s.', student.registration_no))
        if len(self) == 1:
            return self.action_view_student()
        return True

    def action_view_student(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'madrasha.student',
            'res_id': self.student_id.id, 'view_mode': 'form',
        }

    def action_view_invoice(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'account.move',
            'res_id': self.invoice_id.id, 'view_mode': 'form',
        }
