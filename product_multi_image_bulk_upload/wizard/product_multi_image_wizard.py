# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductMultiImageWizard(models.TransientModel):
    """Dynamic / bulk creation of Extra Product Media (product.image)
    records for a product.template, so several website gallery images
    can be added in a single action instead of one at a time.
    """
    _name = 'product.multi.image.wizard'
    _description = 'Bulk Add Product Website Images'

    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Product',
        required=True,
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        string='Images',
        help='Select one or more image files. Each selected file will '
             'become a separate Extra Product Media image shown in the '
             'website product gallery.',
    )

    def action_add_images(self):
        self.ensure_one()
        if not self.attachment_ids:
            return {'type': 'ir.actions.act_window_close'}

        product_image = self.env['product.image']
        existing_sequences = self.product_tmpl_id.product_template_image_ids.mapped('sequence')
        sequence = (max(existing_sequences) if existing_sequences else 0) + 10

        for attachment in self.attachment_ids:
            if not attachment.datas:
                continue
            product_image.create({
                'product_tmpl_id': self.product_tmpl_id.id,
                'name': attachment.name,
                'image_1920': attachment.datas,
                'sequence': sequence,
            })
            sequence += 10

        # Belt-and-suspenders: force every worker process to drop any
        # cached (ormcache) computations that may reference this
        # product's image list, so the website reflects the new
        # images immediately instead of only after a module upgrade
        # or worker restart.
        self.env.registry.clear_cache()
        self.product_tmpl_id.invalidate_recordset()

        return {'type': 'ir.actions.act_window_close'}
