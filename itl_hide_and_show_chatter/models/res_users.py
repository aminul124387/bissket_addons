from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    enable_chatter_button = fields.Boolean(
        string='Enable Chatter Toggle', default=True,
        help='When checked, the chatter starts hidden on forms and this user gets the Show / Hide Chatter buttons. '
             'When unchecked (and no group enables it), the chatter is always visible.')

    @api.model
    def get_chatter_toggle_flag(self):
        user = self.env.user
        return {'user_id': user.id, 'enable_chatter_button': int(user.enable_chatter_button)}

    @api.model
    def get_chatter_toggle_group_flag(self):
        user = self.env.user
        return {'user_id': user.id,
                'enable_chatter_group': int(any(user.all_group_ids.mapped('enable_chatter_group')))}
