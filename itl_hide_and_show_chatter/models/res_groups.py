from odoo import fields, models


class ResGroups(models.Model):
    _inherit = 'res.groups'

    enable_chatter_group = fields.Boolean(
        string='Enable Chatter Toggle', default=False,
        help='Members of this group get the Show / Hide Chatter buttons, whatever their own user setting is.')
