from odoo import _, api, fields, models
from odoo.exceptions import UserError


class IsmMarksEntry(models.TransientModel):
    _name = 'ism.marks.entry'
    _description = 'Marks Entry'

    exam_id = fields.Many2one('ism.exam', required=True, domain=[('state', 'in', ('scheduled', 'marking'))])
    class_id = fields.Many2one('ism.class', required=True, domain="[('id', 'in', exam_class_ids)]")
    exam_class_ids = fields.Many2many(related='exam_id.class_ids')
    section_id = fields.Many2one('ism.section', domain="[('class_id', '=', class_id)]",
                                 help='Leave empty to enter marks for every section.')
    subject_id = fields.Many2one('ism.subject', required=True, domain="[('id', 'in', subject_ids)]")
    subject_ids = fields.Many2many('ism.subject', compute='_compute_subject_ids', string='Exam Subjects')

    @api.depends('exam_id', 'class_id')
    def _compute_subject_ids(self):
        for rec in self:
            lines = rec.exam_id.subject_line_ids.filtered(lambda l: l.class_id == rec.class_id)
            teacher = self.env['ism.teacher']._current()
            if teacher and not self.env.user.has_group('ideal_school_management.group_school_office'):
                own = lines.filtered(lambda l: l.examiner_id == teacher or teacher in l.subject_id.teacher_ids)
                lines = own or lines
            rec.subject_ids = lines.subject_id

    def action_open(self):
        self.ensure_one()
        # Teachers may only read exams and results, but opening marks entry starts marking and creates
        # missing result sheets (e.g. for a late admission): do that bookkeeping as superuser.
        exam = self.exam_id.sudo()
        if exam.state == 'scheduled':
            exam.action_start_marking()
        else:
            exam._generate_results()
        domain = [('exam_id', '=', self.exam_id.id), ('class_id', '=', self.class_id.id),
                  ('subject_id', '=', self.subject_id.id)]
        if self.section_id:
            domain.append(('section_id', '=', self.section_id.id))
        if not self.env['ism.exam.result.line'].search_count(domain):
            raise UserError(_('No student sits %(subject)s in %(klass)s.', subject=self.subject_id.name,
                              klass=self.section_id.display_name or self.class_id.name))
        line = self.exam_id.subject_line_ids.filtered(
            lambda l: l.class_id == self.class_id and l.subject_id == self.subject_id)[:1]
        has_parts = bool(line.cq_full or line.mcq_full or line.practical_full)
        view = self.env.ref('ideal_school_management.view_ism_marks_entry_parts_list' if has_parts
                            else 'ideal_school_management.view_ism_marks_entry_list')
        return {
            'type': 'ir.actions.act_window',
            'name': _('Marks: %(subject)s - %(where)s', subject=self.subject_id.name,
                      where=self.section_id.display_name or self.class_id.name),
            'res_model': 'ism.exam.result.line',
            'view_mode': 'list',
            'views': [(view.id, 'list')],
            'domain': domain,
            'context': {'create': False, 'delete': False},
            'target': 'current',
        }
