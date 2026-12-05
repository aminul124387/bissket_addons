from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class MadrashaHifzLog(models.Model):
    _name = 'madrasha.hifz.log'
    _description = 'Hifz Progress (Sabaq / Sabqi / Manzil)'
    _order = 'date desc, student_id'
    _rec_name = 'student_id'

    student_id = fields.Many2one('madrasha.student', string='Student', required=True, index=True,
                                 domain=[('student_type_id.is_hifz', '=', True), ('state', '=', 'active')])
    class_id = fields.Many2one(related='student_id.class_id', store=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    teacher_id = fields.Many2one(
        'madrasha.teacher', string='Teacher',
        default=lambda self: self.env['madrasha.teacher'].search([('user_id', '=', self.env.uid)], limit=1))

    # Sabaq: new lesson
    sabaq_para = fields.Integer(string='Sabaq Para (Juz)')
    sabaq_surah = fields.Char(string='Surah')
    sabaq_from_ayah = fields.Integer(string='From Ayah')
    sabaq_to_ayah = fields.Integer(string='To Ayah')
    sabaq_lines = fields.Integer(string='Lines / Pages')
    # Sabqi: recent revision
    sabqi_para = fields.Char(string='Sabqi (Recent Revision)', help='e.g. Para 4-5')
    # Manzil: old revision
    manzil_para = fields.Char(string='Manzil (Old Revision)', help='e.g. Para 1-3')

    quality = fields.Selection([
        ('excellent', 'Excellent (Mumtaz)'),
        ('good', 'Good (Jayyid)'),
        ('average', 'Average'),
        ('weak', 'Weak - Repeat'),
    ], default='good', required=True)
    mistakes = fields.Integer()
    remark = fields.Char()

    @api.constrains('sabaq_para')
    def _check_para(self):
        for rec in self:
            if rec.sabaq_para and not 1 <= rec.sabaq_para <= 30:
                raise ValidationError(_('Para (Juz) must be between 1 and 30.'))
