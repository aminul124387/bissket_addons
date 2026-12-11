from odoo import fields, models

WEEKDAYS = [
    ('0', 'Monday'), ('1', 'Tuesday'), ('2', 'Wednesday'), ('3', 'Thursday'),
    ('4', 'Friday'), ('5', 'Saturday'), ('6', 'Sunday'),
]


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    madrasha_week_start = fields.Selection(
        WEEKDAYS, string='Madrasha Week Starts On', default='5', config_parameter='al_ishra_madrasha.week_start',
        help='First day used by the "This Week" filter of the dashboard.')
    madrasha_weekly_off = fields.Selection(
        WEEKDAYS, string='Weekly Holiday', default='4', config_parameter='al_ishra_madrasha.weekly_off')
    madrasha_motto = fields.Char(string='Madrasha Motto / Tagline', config_parameter='al_ishra_madrasha.motto',
                                 help='Printed on ID cards and receipts.')
