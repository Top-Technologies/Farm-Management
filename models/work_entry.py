# -*- coding: utf-8 -*-
import logging
from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class FarmWorkEntry(models.Model):
    _name = 'farm.work.entry'
    _description = 'Farm Work Entry'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Reference',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('New'),
        tracking=True,
    )
    date = fields.Date(
        string='Work Date',
        required=True,
        default=fields.Date.today,
        tracking=True,
        index=True,
    )

    # Payment / Calculation Type
    entry_type = fields.Selection([
        ('piece_rate', 'Piece Rate'),
        ('fixed', 'Fixed (Daily Rate)'),
    ], string='Payment Type', compute='_compute_entry_type', store=True, readonly=False, tracking=True)

    work_duration = fields.Selection([
        ('half_day', 'Half Day (0.5)'),
        ('full_day', 'Full Day (1.0)'),
        ('one_and_half_day', 'Day and a Half (1.5)'),
        ('two_days', 'Two Days (2.0)'),
    ], string='Work Duration', tracking=True)

    # Employee & FMS Identifiers
    employee_id = fields.Many2one(
        'hr.employee',
        string='Employee',
        required=True,
        tracking=True,
        index=True,
    )
    fms_employee_id = fields.Char(
        string='Employee ID',
        related='employee_id.fms_employee_id',
        store=True,
        readonly=True,
        index=True,
        help='Auto-generated identifier in format: [FarmCode][TypeCode][SequentialNumber] (e.g. FM01T0001, FM03Z5283)',
    )
    new_emp_id = fields.Char(
        string='New Employee ID',
        related='employee_id.new_emp_id',
        store=True,
        readonly=True,
        index=True,
    )
    designated_id = fields.Char(
        string='Designated ID',
        tracking=True,
        index=True,
        help='Optional custom/external Designated ID for this work entry.',
    )
    employee_type = fields.Selection(
        related='employee_id.farm_employee_type',
        string='Employee Classification',
        store=True,
        readonly=True,
    )

    # Farm Location Hierarchy (Auto-filled based on current location)
    farm_id = fields.Many2one(
        'farm.farm',
        string='Farm',
        required=True,
        tracking=True,
        index=True,
    )
    sub_farm_id = fields.Many2one(
        'farm.sub.farm',
        string='Sub Farm',
        domain="[('farm_id', '=', farm_id)]",
        tracking=True,
    )
    sub_unit_id = fields.Many2one(
        'farm.sub.unit',
        string='Sub Unit',
        domain="[('sub_farm_id', '=', sub_farm_id)]",
        tracking=True,
    )
    block_id = fields.Many2one(
        'farm.block',
        string='Block',
        domain="[('sub_unit_id', '=', sub_unit_id)]",
        tracking=True,
    )

    # Activity Linkage
    activity_id = fields.Many2one(
        'farm.activity',
        string='Activity',
        required=True,
        tracking=True,
        index=True,
    )
    activity_code = fields.Char(
        string='Activity Code',
        related='activity_id.code',
        readonly=True,
    )

    # Rates & Units
    uom_name = fields.Char(
        string='Unit of Measure',
        compute='_compute_rates',
        store=True,
        readonly=False,
    )
    norm_rate = fields.Float(
        string='Applied Rate',
        compute='_compute_rates',
        store=True,
        readonly=False,
        digits=(16, 2),
        tracking=True,
        help='Applicable productivity rate per unit (Piece Rate) or daily/half-day wage rate (Temporary Worker).',
    )
    score_value = fields.Float(
        string='Score / Days',
        required=True,
        default=1.0,
        digits=(16, 2),
        tracking=True,
        help='Amount of work performed (Score/Qty for Piece Rate, or 1.0 / 0.5 for Temporary Days).',
    )
    total_amount = fields.Float(
        string='Total Payment (Birr)',
        compute='_compute_total_amount',
        store=True,
        digits=(16, 2),
        tracking=True,
        help='Calculated total payment amount in Birr.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='company_id.currency_id',
    )

    # Analytical & Reporting Fields (for Pivot, Graph & Summary Reports)
    work_done_qty = fields.Float(
        string='Work Done (Qty/Score)',
        compute='_compute_report_metrics',
        store=True,
        digits=(16, 2),
        aggregator='sum',
        help='Volume of work output achieved.',
    )
    work_days = fields.Float(
        string='Days Worked',
        compute='_compute_report_metrics',
        store=True,
        digits=(16, 2),
        aggregator='sum',
        help='Normalized days worked (1.0 for full day, 0.5 for half day, 1.5 for 1.5 days).',
    )
    amount_paid = fields.Float(
        string='Amount Paid (Birr)',
        compute='_compute_report_metrics',
        store=True,
        digits=(16, 2),
        aggregator='sum',
        help='Labor payment already settled in paid payslips.',
    )
    amount_in_payroll = fields.Float(
        string='Amount In Payroll (Birr)',
        compute='_compute_report_metrics',
        store=True,
        digits=(16, 2),
        aggregator='sum',
        help='Labor payment currently queued in an open payslip batch.',
    )
    amount_unpaid = fields.Float(
        string='Amount Unpaid (Birr)',
        compute='_compute_report_metrics',
        store=True,
        digits=(16, 2),
        aggregator='sum',
        help='Unpaid labor liability pending payroll processing.',
    )
    entry_count = fields.Integer(
        string='Entries Count',
        default=1,
        aggregator='sum',
        help='Count of work entries for aggregation in reports.',
    )
    employee_gender = fields.Selection(
        related='employee_id.gender',
        string='Worker Gender',
        store=True,
        readonly=True,
    )

    # Status Workflow
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('approved', 'Approved'),
        ('cancelled', 'Cancelled'),
    ], string='Status', default='draft', tracking=True, index=True)

    # Payroll & Payment Integration
    payment_status = fields.Selection([
        ('unpaid', 'Unpaid'),
        ('in_payroll', 'In Payroll'),
        ('paid', 'Paid'),
    ], string='Payment Status', default='unpaid', required=True, tracking=True, index=True)

    payslip_id = fields.Many2one(
        'hr.payslip',
        string='Payslip',
        readonly=True,
        copy=False,
        ondelete='set null',
        tracking=True,
        index=True,
    )
    payslip_run_id = fields.Many2one(
        'hr.payslip.run',
        string='Payslip Batch',
        readonly=True,
        copy=False,
        ondelete='set null',
        tracking=True,
        index=True,
    )
    paid_date = fields.Date(
        string='Payment Date',
        readonly=True,
        copy=False,
        tracking=True,
    )

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='farm_id.company_id',
        store=True,
        readonly=True,
    )
    notes = fields.Text(string='Notes / Remarks')

    @api.constrains('activity_id', 'score_value')
    def _check_work_entry_validity(self):
        for entry in self:
            if not entry.activity_id:
                raise ValidationError(_("An Activity is required for every work entry!"))
            if entry.score_value <= 0:
                raise ValidationError(_("Work score / days worked must be strictly greater than 0!"))
            if entry.activity_id.type == 'fixed':
                if entry.score_value not in (0.5, 1.0, 1.5, 2.0):
                    raise ValidationError(_(
                        "For fixed rate activities (%s), the score must be strictly 0.5 (Half Day), 1.0 (Full Day), 1.5 (Day and a Half), or 2.0 (Two Days). Received: %s"
                    ) % (entry.activity_id.name, entry.score_value))

    @api.depends('activity_id', 'activity_id.type')
    def _compute_entry_type(self):
        for entry in self:
            if entry.activity_id and entry.activity_id.type:
                entry.entry_type = entry.activity_id.type
            elif not entry.entry_type:
                entry.entry_type = 'piece_rate'

    @api.model
    def _get_employee_location(self, emp):
        if not emp:
            return False, False, False, False
        # 1. Check active transfer
        transfer = self.env['farm.employee.transfer'].search([
            ('employee_id', '=', emp.id),
            ('moving_date', '=', False),
        ], order='transfer_date desc, id desc', limit=1)
        if transfer and transfer.farm_id:
            return transfer.farm_id, transfer.sub_farm_id, transfer.sub_unit_id, transfer.block_id
        # 2. Check initial assignment
        return emp.initial_farm_id, emp.initial_sub_farm_id, emp.initial_sub_unit_id, emp.initial_block_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('farm.work.entry') or _('New')
            # Auto-populate location from employee if not already specified
            if vals.get('employee_id'):
                emp = self.env['hr.employee'].browse(vals['employee_id'])
                target_farm, target_sub_farm, target_sub_unit, target_block = self._get_employee_location(emp)

                if target_farm and not vals.get('farm_id'):
                    vals['farm_id'] = target_farm.id
                if target_sub_farm and not vals.get('sub_farm_id'):
                    vals['sub_farm_id'] = target_sub_farm.id
                if target_sub_unit and not vals.get('sub_unit_id'):
                    vals['sub_unit_id'] = target_sub_unit.id
                if target_block and not vals.get('block_id'):
                    vals['block_id'] = target_block.id
        return super().create(vals_list)

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            emp = self.employee_id
            farm, sub_farm, sub_unit, block = self._get_employee_location(emp)
            self.farm_id = farm
            self.sub_farm_id = sub_farm
            self.sub_unit_id = sub_unit
            self.block_id = block

            # For temporary workers, suggest the default fixed attendance activity if none selected
            if emp.farm_employee_type == 'temporary' and not self.activity_id:
                daily_act = self.env['farm.activity'].search([('type', '=', 'fixed')], limit=1)
                if daily_act:
                    self.activity_id = daily_act
                    self.entry_type = 'fixed'

    @api.onchange('activity_id')
    def _onchange_activity_id(self):
        if self.activity_id:
            self.entry_type = self.activity_id.type
            if self.activity_id.type == 'fixed':
                if self.score_value not in (0.5, 1.0, 1.5, 2.0):
                    self.score_value = 1.0
                duration_inv = {0.5: 'half_day', 1.0: 'full_day', 1.5: 'one_and_half_day', 2.0: 'two_days'}
                self.work_duration = duration_inv.get(self.score_value, 'full_day')

    @api.onchange('work_duration')
    def _onchange_work_duration(self):
        if self.activity_id and self.activity_id.type == 'fixed':
            duration_map = {
                'half_day': 0.5,
                'full_day': 1.0,
                'one_and_half_day': 1.5,
                'two_days': 2.0,
            }
            if self.work_duration in duration_map:
                self.score_value = duration_map[self.work_duration]

    @api.onchange('score_value')
    def _onchange_score_value(self):
        if self.activity_id and self.activity_id.type == 'fixed':
            score_map = {
                0.5: 'half_day',
                1.0: 'full_day',
                1.5: 'one_and_half_day',
                2.0: 'two_days',
            }
            if self.score_value in score_map:
                self.work_duration = score_map[self.score_value]

    @api.depends('activity_id', 'farm_id', 'employee_id', 'employee_id.contract_id.daily_rate', 'entry_type')
    def _compute_rates(self):
        for entry in self:
            rate = 0.0
            uom = False
            is_fixed = (entry.entry_type == 'fixed') or (entry.activity_id and entry.activity_id.type == 'fixed')

            # 0. Priority for Fixed Rate: active contract daily_rate (wage / 30)
            if is_fixed and entry.employee_id and entry.employee_id.contract_id:
                contract = entry.employee_id.contract_id
                if contract.state == 'open' and getattr(contract, 'daily_rate', 0.0) > 0:
                    rate = contract.daily_rate
                    uom = 'Birr/Day'

            if entry.activity_id:
                if not uom:
                    uom = entry.activity_id.uom_name or ('Birr/Day' if entry.activity_id.type == 'fixed' else 'Birr/Kg')
                # 1. Fallback: Look for farm-specific norm
                if rate <= 0 and entry.farm_id:
                    norm_rec = self.env['farm.activity.norm'].search([
                        ('activity_id', '=', entry.activity_id.id),
                        ('farm_id', '=', entry.farm_id.id),
                    ], limit=1)
                    if norm_rec and norm_rec.norm_value > 0:
                        rate = norm_rec.norm_value
                        uom = norm_rec.uom_name or uom

                # 2. Fallback: if no farm-specific norm, check if activity has any configured norm
                if rate <= 0 and entry.activity_id.farm_norm_ids:
                    any_norm = entry.activity_id.farm_norm_ids.filtered(lambda n: n.norm_value > 0)
                    if any_norm:
                        rate = any_norm[0].norm_value
                        uom = any_norm[0].uom_name or uom

            # 3. Only update norm_rate if a positive rate was resolved or norm_rate was not manually set
            if rate > 0:
                entry.norm_rate = rate
            elif not entry.norm_rate:
                entry.norm_rate = 0.0

            if uom:
                entry.uom_name = uom
            elif not entry.uom_name:
                entry.uom_name = 'Birr/Day' if (entry.activity_id and entry.activity_id.type == 'fixed') else 'Birr/Kg'

    @api.depends('score_value', 'norm_rate')
    def _compute_total_amount(self):
        for entry in self:
            entry.total_amount = round((entry.score_value or 0.0) * (entry.norm_rate or 0.0), 2)


    @api.depends('score_value', 'total_amount', 'payment_status', 'entry_type', 'activity_id.type')
    def _compute_report_metrics(self):
        for entry in self:
            entry.work_done_qty = entry.score_value or 0.0
            entry.entry_count = 1

            # Days worked normalization
            if (entry.activity_id and entry.activity_id.type == 'fixed') or entry.entry_type == 'fixed':
                entry.work_days = entry.score_value or 0.0
            else:
                entry.work_days = 1.0 if (entry.score_value or 0.0) > 0 else 0.0

            # Financial status breakdown
            tot = entry.total_amount or 0.0
            if entry.payment_status == 'paid':
                entry.amount_paid = tot
                entry.amount_in_payroll = 0.0
                entry.amount_unpaid = 0.0
            elif entry.payment_status == 'in_payroll':
                entry.amount_paid = 0.0
                entry.amount_in_payroll = tot
                entry.amount_unpaid = 0.0
            else:
                entry.amount_paid = 0.0
                entry.amount_in_payroll = 0.0
                entry.amount_unpaid = tot


    @api.onchange('farm_id')
    def _onchange_farm_id(self):
        if self.sub_farm_id and self.sub_farm_id.farm_id != self.farm_id:
            self.sub_farm_id = False
            self.sub_unit_id = False
            self.block_id = False

    @api.onchange('sub_farm_id')
    def _onchange_sub_farm_id(self):
        if self.sub_farm_id:
            self.farm_id = self.sub_farm_id.farm_id
            if self.sub_unit_id and self.sub_unit_id.sub_farm_id != self.sub_farm_id:
                self.sub_unit_id = False
                self.block_id = False

    @api.onchange('sub_unit_id')
    def _onchange_sub_unit_id(self):
        if self.sub_unit_id:
            self.sub_farm_id = self.sub_unit_id.sub_farm_id
            self.farm_id = self.sub_unit_id.farm_id
            if self.block_id and self.block_id.sub_unit_id != self.sub_unit_id:
                self.block_id = False

    @api.onchange('block_id')
    def _onchange_block_id(self):
        if self.block_id:
            self.sub_unit_id = self.block_id.sub_unit_id
            self.sub_farm_id = self.block_id.sub_farm_id
            self.farm_id = self.block_id.farm_id

    # State Workflow Actions
    def action_confirm(self):
        for entry in self:
            if not entry.activity_id:
                raise ValidationError(_("Please select an Activity for this work entry!"))
            if entry.score_value <= 0:
                raise ValidationError(_("Score / Days worked must be greater than zero!"))
            if entry.activity_id.type == 'fixed' and entry.score_value not in (0.5, 1.0, 1.5, 2.0):
                raise ValidationError(_(
                    "For fixed rate activities (%s), the score must be strictly 0.5 (Half Day), 1.0 (Full Day), 1.5 (Day and a Half), or 2.0 (Two Days). Received: %s"
                ) % (entry.activity_id.name, entry.score_value))

            # Auto-recompute rate and total if missing/zero
            if not entry.norm_rate or entry.norm_rate <= 0:
                entry._compute_rates()
            entry._compute_total_amount()

            if entry.total_amount <= 0:
                raise ValidationError(_(
                    "Cannot confirm work entry '%s': The calculated total payment is 0.00 Birr!\n"
                    "Please ensure a valid rate is configured for activity '%s' on farm '%s' (in Farm Activities > Farm Norms), or enter a rate in the Applied Rate field."
                ) % (entry.name, entry.activity_id.name, entry.farm_id.name if entry.farm_id else 'Unspecified'))

            entry.state = 'confirmed'

    def action_approve(self):
        """Deprecated: Work entries are now directly finalized upon confirmation."""
        return self.action_confirm()

    def action_recompute_rates_and_totals(self):
        """Recalculate norm_rate and total_amount for selected work entries based on activity norms."""
        for entry in self:
            if entry.payment_status == 'paid':
                continue
            entry._compute_rates()
            entry._compute_total_amount()
            if entry.state == 'approved':
                entry.state = 'confirmed'
        return True

    def action_draft(self):
        for entry in self:
            if entry.payment_status == 'paid':
                raise ValidationError(_("Cannot reset a Paid work entry to Draft! Please refund/cancel the associated payslip first."))
            entry.state = 'draft'
            entry.payment_status = 'unpaid'
            entry.payslip_id = False
            entry.payslip_run_id = False
            entry.paid_date = False

    def action_cancel(self):
        for entry in self:
            if entry.payment_status == 'paid':
                raise ValidationError(_("Cannot cancel a Paid work entry! Please refund/cancel the associated payslip first."))
            entry.state = 'cancelled'
            entry.payment_status = 'unpaid'
            entry.payslip_id = False
            entry.payslip_run_id = False
            entry.paid_date = False

    def write(self, vals):
        # If payslip link is removed and payment_status is not explicitly passed, auto-revert to unpaid
        if ('payslip_id' in vals and not vals['payslip_id']) or ('payslip_run_id' in vals and not vals['payslip_run_id']):
            if 'payment_status' not in vals:
                for entry in self:
                    if entry.payment_status == 'in_payroll':
                        vals['payment_status'] = 'unpaid'
                        vals['paid_date'] = False
                        break
        return super().write(vals)

    def init(self):
        super().init()
        # 1. Backfill any existing records without payment_status
        # 2. Fix any orphaned records that are 'in_payroll' but have no payslip_id and no payslip_run_id
        # 3. Update any old temporary_rate entry_type to fixed
        # 4. Migrate any 'approved' entries to 'confirmed' (since confirm now directly finalizes)
        # 5. Auto-fix any work entries that have 0 norm_rate or 0 total_amount by matching activity norms
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute("""
                    UPDATE farm_work_entry
                    SET payment_status = 'unpaid',
                        payslip_id = NULL,
                        payslip_run_id = NULL,
                        paid_date = NULL
                    WHERE payment_status IS NULL 
                       OR (payment_status = 'in_payroll' AND (payslip_id IS NULL AND payslip_run_id IS NULL));

                    UPDATE farm_work_entry
                    SET entry_type = 'fixed'
                    WHERE entry_type = 'temporary_rate';

                    UPDATE farm_work_entry
                    SET state = 'confirmed'
                    WHERE state = 'approved';

                    -- Backfill missing farm location from employee initial assignment if null
                    UPDATE farm_work_entry we
                    SET farm_id = emp.initial_farm_id,
                        sub_farm_id = COALESCE(we.sub_farm_id, emp.initial_sub_farm_id),
                        sub_unit_id = COALESCE(we.sub_unit_id, emp.initial_sub_unit_id),
                        block_id = COALESCE(we.block_id, emp.initial_block_id)
                    FROM hr_employee emp
                    WHERE we.employee_id = emp.id
                      AND we.farm_id IS NULL
                      AND emp.initial_farm_id IS NOT NULL;

                    -- Auto-fix any work entries that have 0 norm_rate or 0 total_amount by matching farm activity norms
                    UPDATE farm_work_entry we
                    SET norm_rate = fan.norm_value,
                        total_amount = ROUND((we.score_value * fan.norm_value)::numeric, 2)
                    FROM farm_activity_norm fan
                    WHERE we.activity_id = fan.activity_id
                      AND we.farm_id = fan.farm_id
                      AND (we.norm_rate IS NULL OR we.norm_rate = 0 OR we.total_amount IS NULL OR we.total_amount = 0)
                      AND fan.norm_value > 0
                      AND we.payment_status != 'paid';

                    -- Fallback: If farm-specific norm was not found, use any active norm configured for that activity
                    UPDATE farm_work_entry we
                    SET norm_rate = sub.norm_value,
                        total_amount = ROUND((we.score_value * sub.norm_value)::numeric, 2)
                    FROM (
                        SELECT DISTINCT ON (activity_id) activity_id, norm_value
                        FROM farm_activity_norm
                        WHERE norm_value > 0
                        ORDER BY activity_id, id ASC
                    ) sub
                    WHERE we.activity_id = sub.activity_id
                      AND (we.norm_rate IS NULL OR we.norm_rate = 0 OR we.total_amount IS NULL OR we.total_amount = 0)
                      AND we.payment_status != 'paid';

                    -- Recompute total_amount where norm_rate exists but total_amount was 0
                    UPDATE farm_work_entry
                    SET total_amount = ROUND((score_value * norm_rate)::numeric, 2)
                    WHERE (total_amount IS NULL OR total_amount = 0)
                      AND norm_rate > 0
                      AND score_value > 0
                      AND payment_status != 'paid';

                    -- Backfill uom_name from activity if null or empty
                    UPDATE farm_work_entry we
                    SET uom_name = fa.uom_name
                    FROM farm_activity fa
                    WHERE we.activity_id = fa.id
                      AND (we.uom_name IS NULL OR we.uom_name = '')
                      AND fa.uom_name IS NOT NULL;
                """)
        except Exception as e:
            _logger.warning("FarmWorkEntry.init() migration warning: %s", e)

