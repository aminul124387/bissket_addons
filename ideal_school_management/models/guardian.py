from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .school_config import check_bd_mobile, local_bd_mobile, normalize_bd_mobile

RELATIONS = [
    ('father', 'Father'),
    ('mother', 'Mother'),
    ('brother', 'Brother'),
    ('sister', 'Sister'),
    ('uncle', 'Uncle'),
    ('aunt', 'Aunt'),
    ('grandparent', 'Grandparent'),
    ('other', 'Other'),
]


class IsmGuardian(models.Model):
    _name = 'ism.guardian'
    _description = 'Parent / Guardian'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'image.mixin']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    name_bn = fields.Char(string='Name (Bangla)')
    relation = fields.Selection(RELATIONS, default='father', required=True)
    mobile = fields.Char(required=True, tracking=True)
    whatsapp = fields.Char(string='WhatsApp', help='Leave empty to use the mobile number.')
    email = fields.Char(tracking=True)
    nid = fields.Char(string='NID No.')
    occupation = fields.Char()
    monthly_income = fields.Monetary()
    address = fields.Text()
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    partner_id = fields.Many2one('res.partner', string='Contact', readonly=True, copy=False,
                                 help='Contact used for invoices, e-mails and portal access (created automatically).')
    user_id = fields.Many2one('res.users', string='Portal User', compute='_compute_user_id')
    portal_access = fields.Boolean(compute='_compute_user_id')
    student_ids = fields.Many2many('ism.student', 'ism_student_guardian_rel', 'guardian_id', 'student_id',
                                   string='Children')
    student_count = fields.Integer(compute='_compute_student_count')
    meeting_ids = fields.One2many('ism.meeting', 'guardian_id', string='Meetings')
    active = fields.Boolean(default=True)

    _mobile_uniq = models.Constraint('UNIQUE(mobile, company_id)', 'Another guardian has this mobile number.')

    @api.constrains('mobile', 'whatsapp')
    def _check_mobile(self):
        for rec in self:
            check_bd_mobile(rec.mobile, rec.env._('Mobile'), rec.env)
            check_bd_mobile(rec.whatsapp, rec.env._('WhatsApp'), rec.env)

    @api.depends('student_ids')
    def _compute_student_count(self):
        for rec in self:
            rec.student_count = len(rec.student_ids)

    @api.depends('partner_id.user_ids', 'partner_id.user_ids.active')
    def _compute_user_id(self):
        for rec in self:
            user = rec.partner_id.with_context(active_test=False).user_ids[:1]
            rec.user_id = user
            rec.portal_access = bool(user and user.active)

    @api.depends('name', 'relation', 'mobile')
    def _compute_display_name(self):
        relations = dict(RELATIONS)
        for rec in self:
            rec.display_name = '%s (%s)' % (rec.name, relations.get(rec.relation, '')) if rec.name else ''

    @staticmethod
    def _clean_numbers(vals):
        for key in ('mobile', 'whatsapp'):
            if vals.get(key):
                vals[key] = local_bd_mobile(vals[key])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._clean_numbers(dict(v)) for v in vals_list]
        guardians = super().create(vals_list)
        guardians._ensure_partner()
        return guardians

    def write(self, vals):
        res = super().write(self._clean_numbers(dict(vals)))
        if {'name', 'mobile', 'email', 'address'} & set(vals):
            for rec in self.filtered('partner_id'):
                rec.partner_id.sudo().write(rec._partner_vals())
        return res

    def _partner_vals(self):
        self.ensure_one()
        return {
            'name': self.name,
            'phone': self.mobile,
            'email': self.email or False,
            'street': (self.address or '')[:128] or False,
            'country_id': self.env.ref('base.bd', raise_if_not_found=False).id or False,
        }

    def _ensure_partner(self):
        for rec in self.filtered(lambda g: not g.partner_id):
            vals = rec._partner_vals()
            vals.update(company_id=False, customer_rank=1)
            rec.partner_id = self.env['res.partner'].sudo().create(vals)

    def _whatsapp_number(self):
        self.ensure_one()
        return normalize_bd_mobile(self.whatsapp or self.mobile)

    @api.model
    def _find_or_create(self, vals):
        """Match a guardian by mobile number, otherwise create one."""
        mobile = vals.get('mobile')
        guardian = self.browse()
        if mobile:
            wanted = normalize_bd_mobile(mobile)
            guardian = self.search([('mobile', 'in', [mobile, local_bd_mobile(mobile)])], limit=1)
            if not guardian and wanted:
                guardian = self.search([]).filtered(lambda g: normalize_bd_mobile(g.mobile) == wanted)[:1]
        if guardian:
            update = {k: v for k, v in vals.items() if v and not guardian[k]}
            if update:
                guardian.write(update)
            return guardian
        return self.create(vals)

    # ------------------------------------------------------------------
    # Portal access
    # ------------------------------------------------------------------
    def action_grant_portal(self):
        """Create (or reactivate) a portal login for the guardian and e-mail the invitation."""
        missing = self.filtered(lambda g: not g.email)
        if missing:
            raise UserError(_('Add an e-mail address for: %s', ', '.join(missing.mapped('name'))))
        self._ensure_partner()
        wizard = self.env['portal.wizard'].sudo().create({'partner_ids': [(6, 0, self.partner_id.ids)]})
        for line in wizard.user_ids:
            if not line.is_portal and not line.is_internal:
                line.action_grant_access()
        self.invalidate_recordset(['user_id', 'portal_access'])
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'type': 'success', 'message': _('Portal invitation sent to %s guardian(s).', len(self))},
        }

    def action_revoke_portal(self):
        wizard = self.env['portal.wizard'].sudo().create({'partner_ids': [(6, 0, self.partner_id.ids)]})
        for line in wizard.user_ids.filtered('is_portal'):
            line.action_revoke_access()
        self.invalidate_recordset(['user_id', 'portal_access'])
        return True

    def action_view_students(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_student')
        action['domain'] = [('guardian_ids', 'in', self.id)]
        action['context'] = {'default_guardian_ids': [(6, 0, self.ids)], 'default_primary_guardian_id': self.id}
        return action

    def action_view_invoices(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('ideal_school_management.action_ism_fee_invoice')
        action['domain'] = [('partner_id', '=', self.partner_id.id), ('ism_student_id', '!=', False)]
        action['context'] = {}
        return action

    def action_send_whatsapp(self):
        self.ensure_one()
        number = self._whatsapp_number()
        if not number:
            raise UserError(_('%s has no valid WhatsApp number.', self.name))
        return {'type': 'ir.actions.act_url', 'url': 'https://wa.me/%s' % number, 'target': 'new'}
