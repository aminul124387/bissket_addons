from odoo import _, api, fields, models
from odoo.exceptions import UserError


class IsmCertificateGenerate(models.TransientModel):
    _name = 'ism.certificate.generate'
    _description = 'Generate Certificates for a Class'

    class_id = fields.Many2one('ism.class', string='Class', required=True)
    section_ids = fields.Many2many('ism.section', string='Sections', domain="[('class_id', '=', class_id)]")
    type_id = fields.Many2one('ism.certificate.type', string='Certificate', required=True,
                              domain="['|', ('class_ids', '=', False), ('class_ids', 'in', class_id)]")
    needs_exam = fields.Boolean(related='type_id.needs_exam')
    exam_id = fields.Many2one('ism.exam', string='Exam', domain="[('class_ids', 'in', class_id), ('state', '=', 'published')]")
    passed_only = fields.Boolean(string='Passed Students Only', default=True)
    student_ids = fields.Many2many('ism.student', string='Students',
                                   help='Leave empty for every active student of the class / sections.')
    issue_date = fields.Date(default=fields.Date.context_today, required=True)
    issue_now = fields.Boolean(string='Issue Immediately', default=True)

    def _get_students(self):
        if self.student_ids:
            return self.student_ids
        domain = [('class_id', '=', self.class_id.id), ('state', '=', 'active')]
        if self.section_ids:
            domain.append(('section_id', 'in', self.section_ids.ids))
        return self.env['ism.student'].search(domain)

    def action_generate(self):
        self.ensure_one()
        if self.type_id.class_ids and self.class_id not in self.type_id.class_ids:
            raise UserError(_('%(cert)s is not issued for %(klass)s.', cert=self.type_id.name, klass=self.class_id.name))
        if self.type_id.needs_exam and not self.exam_id:
            raise UserError(_('Select the exam whose result is printed on the certificate.'))
        results = {r.student_id.id: r for r in self.exam_id.result_ids} if self.exam_id else {}
        vals_list = []
        for student in self._get_students():
            result = results.get(student.id)
            if self.type_id.needs_exam and (not result or (self.passed_only and result.result != 'pass')):
                continue
            vals_list.append({
                'type_id': self.type_id.id, 'student_id': student.id, 'issue_date': self.issue_date,
                'result_id': result.id if result else False,
            })
        if not vals_list:
            raise UserError(_('No student qualifies for this certificate.'))
        certificates = self.env['ism.certificate'].create(vals_list)
        if self.issue_now:
            certificates.action_issue()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_certificate')
        action['domain'] = [('id', 'in', certificates.ids)]
        action['context'] = {}
        return action
