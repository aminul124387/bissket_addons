from odoo import fields, models


class MadrashaNotice(models.Model):
    _name = 'madrasha.notice'
    _description = 'Notice Board'
    _inherit = ['mail.thread']
    _order = 'pinned desc, date desc, id desc'

    name = fields.Char(string='Title', required=True, tracking=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    expiry_date = fields.Date(string='Show Until')
    priority = fields.Selection([
        ('normal', 'Normal'),
        ('important', 'Important'),
        ('urgent', 'Urgent'),
    ], default='normal', required=True)
    audience = fields.Selection([
        ('all', 'Everyone'),
        ('students', 'Students'),
        ('teachers', 'Teachers'),
        ('guardians', 'Guardians'),
    ], default='all', required=True)
    class_ids = fields.Many2many('madrasha.class', string='Only for Classes')
    content = fields.Html()
    pinned = fields.Boolean()
    state = fields.Selection([('draft', 'Draft'), ('published', 'Published')], default='draft', tracking=True,
                             required=True)
    active = fields.Boolean(default=True)

    def action_publish(self):
        self.write({'state': 'published'})

    def action_draft(self):
        self.write({'state': 'draft'})

    def _is_visible_today(self):
        today = fields.Date.context_today(self)
        return self.filtered(lambda n: n.state == 'published' and n.date <= today
                             and (not n.expiry_date or n.expiry_date >= today))
