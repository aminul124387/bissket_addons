from odoo import fields, models


class MiyakoHomeBanner(models.Model):
    _name = 'miyako.home.banner'
    _description = 'Miyako Homepage Banner'
    _order = 'position, sequence, id'

    name = fields.Char('Title', required=True, translate=True)
    tag_line = fields.Char('Small Label', translate=True, help="Short text above the title, e.g. 'New Arrival'.")
    subtitle = fields.Char(translate=True)
    image = fields.Image(
        max_width=1920, max_height=1080,
        help="Hero slide: wide image (about 1600x600). Promo tile: about 800x400. "
             "Without an image a coloured background is used.")
    product_image = fields.Image(
        'Product Picture', max_width=1024, max_height=1024,
        help="Optional product photo shown in a white card on the right side of a Main Slider banner.")
    button_text = fields.Char(default='Shop Now', translate=True)
    button_url = fields.Char(default='/shop')
    position = fields.Selection(
        [('hero', 'Main Slider'), ('promo', 'Promo Tile (below categories)')],
        default='hero', required=True)
    style = fields.Selection(
        [('blue', 'Blue'), ('orange', 'Orange'), ('dark', 'Dark'), ('teal', 'Teal')],
        string='Colour', default='blue', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    website_id = fields.Many2one('website', ondelete='cascade', help="Leave empty to show on all websites.")
