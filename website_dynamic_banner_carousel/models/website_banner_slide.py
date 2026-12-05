# -*- coding: utf-8 -*-
from odoo import api, fields, models


class WebsiteBannerSlide(models.Model):
    """A single slide for the Dynamic Banner Carousel website snippet.

    Managed centrally in the backend so the carousel content can be
    updated (added, reordered, scheduled, published/unpublished)
    without editing the page itself.
    """
    _name = 'website.banner.slide'
    _description = 'Website Dynamic Banner Slide'
    _order = 'sequence, id'

    name = fields.Char(string='Title')
    subtitle = fields.Char(string='Subtitle')
    image_1920 = fields.Image(string='Banner Image', required=True, max_width=1920, max_height=1080)
    button_label = fields.Char(string='Button Label')
    button_url = fields.Char(string='Button Link')
    sequence = fields.Integer(default=10)
    is_published = fields.Boolean(string='Published', default=True)
    website_id = fields.Many2one(
        'website',
        string='Website',
        help='Only show this slide on this website. Leave empty to show on all websites.',
    )
    date_start = fields.Datetime(string='Start Date', help='Leave empty to show immediately.')
    date_end = fields.Datetime(string='End Date', help='Leave empty to never expire.')

    @api.model
    def _get_website_slides(self, website=None):
        """Return the slides that should currently display on the
        given (or current) website, in display order."""
        website = website or self.env['website'].get_current_website()
        now = fields.Datetime.now()
        domain = [
            ('is_published', '=', True),
            '|', ('website_id', '=', False), ('website_id', '=', website.id),
            '|', ('date_start', '=', False), ('date_start', '<=', now),
            '|', ('date_end', '=', False), ('date_end', '>=', now),
        ]
        return self.search(domain, order='sequence, id')
