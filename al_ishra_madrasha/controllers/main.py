import json

from odoo import fields, http
from odoo.http import content_disposition, request


class MadrashaDashboardController(http.Controller):

    @http.route('/madrasha/dashboard/xlsx', type='http', auth='user', methods=['POST'])
    def dashboard_xlsx(self, filters='{}', **kw):
        try:
            filters = json.loads(filters) or {}
        except ValueError:
            filters = {}
        if not isinstance(filters, dict):
            filters = {}
        content = request.env['madrasha.dashboard'].get_xlsx(filters)
        filename = 'madrasha_dashboard_%s.xlsx' % fields.Date.context_today(request.env.user)
        return request.make_response(content, headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition(filename)),
        ])
