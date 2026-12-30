from odoo import models, fields, api, _
from odoo.exceptions import ValidationError
from odoo.tools import html_escape
# pyrefly: ignore[missing-import]
from markupsafe import Markup
import logging

_logger = logging.getLogger(__name__)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _default_farm_employee_type(self):
        user = self.env.user
        allowed = user._get_allowed_farm_employee_types()
        if allowed and len(allowed) == 1:
            return allowed[0]
        if 'temporary' in allowed:
            return 'temporary'
        if 'cpw' in allowed:
            return 'cpw'
        if allowed:
            return allowed[0]
        return 'temporary'

    # Agricultural Employee Classification (Mandatory in UI/Validation; DB nullable to prevent DDL lock contention during module upgrades)
    farm_employee_type = fields.Selection([
        ('head_office', 'Head Office (ዋና መ/ቤት)'),
        ('jimma_head_office', 'Jimma Head Office (የጅማ ዋና መ/ቤት)'),
        ('bebeka_head_office', 'Bebeka Head Office (የበበቃ ዋና መ/ቤት)'),
        ('permanent', 'Farm (የእርሻ)'),
        ('temporary', 'Temporary (ጊዜያዊ)'),
        ('zemach', 'Zemach / Seasonal (ዘመች)'),
        ('cpw', 'CPW'),
    ], string='Employee Classification', default=_default_farm_employee_type, required=False, tracking=True)

    # Sub Function flag (Used for filtering employees in API calls)
    sub_function_choice = fields.Selection([
        ('yes', 'Yes'),
        ('no', 'No'),
    ], string='Sub Function', tracking=True,
       help='Select whether this employee belongs to a Sub Function (mandatory before saving).')

    is_sub_function = fields.Boolean(
        string='Sub Function',
        compute='_compute_is_sub_function',
        inverse='_inverse_is_sub_function',
        store=True,
        tracking=True,
        help='Check if this employee belongs to a Sub Function (used for API and workforce filtering).'
    )

    @api.depends('sub_function_choice')
    def _compute_is_sub_function(self):
        for emp in self:
            emp.is_sub_function = (emp.sub_function_choice == 'yes')

    def _inverse_is_sub_function(self):
        for emp in self:
            emp.sub_function_choice = 'yes' if emp.is_sub_function else 'no'

    @api.constrains('farm_employee_type', 'initial_sub_unit_id')
    def _check_hud_assignment(self):
        for emp in self:
            if emp.farm_employee_type in ('permanent', 'temporary', 'zemach') and not emp.initial_sub_unit_id:
                raise ValidationError(_(
                    "Assigned Sub Unit is required for Farm employees (Permanent, Temporary, and Zemach)."
                ))

    # Employment Term: Contract vs Permanent (Applicable for Head Office and Farm employees)
    employment_term = fields.Selection([
        ('permanent', 'Permanent (ቋሚ)'),
        ('contract', 'Contract (ኮንትራት)'),
    ], string='Employment Type', default='permanent', tracking=True,
       help='Specifies whether this Head Office or Farm employee is on a Permanent or Contract term.')


    # Agricultural Placement Fields
    initial_farm_id = fields.Many2one(
        'farm.farm',
        string='Assigned Farm',
        help='The farm to which this employee is assigned for ID generation and baseline placement.',
        tracking=True,
    )
    initial_sub_farm_id = fields.Many2one(
        'farm.sub.farm',
        string='Assigned Sub Farm',
        domain="[('farm_id', '=', initial_farm_id)]",
        help='The sub farm to which this employee is assigned.',
        tracking=True,
    )
    initial_sub_unit_id = fields.Many2one(
        'farm.sub.unit',
        string='Assigned Sub Unit',
        domain="[('sub_farm_id', '=', initial_sub_farm_id)]",
        help='The sub unit where this field worker operates.',
        tracking=True,
    )
    initial_block_id = fields.Many2one(
        'farm.block',
        string='Assigned Block (Optional)',
        domain="[('sub_unit_id', '=', initial_sub_unit_id)]",
        help='Optional specific block assignment.',
        tracking=True,
    )

    # FMS & Employee Identifiers (Format: [FarmCode][TypeCode][Seq] e.g. FM01T0001)
    employee_code = fields.Char(
        string='Employee ID / Number',
        copy=False,
        readonly=True,
        help='Unique employee sequential code e.g. FM01T0001, FM03Z5283',
    )
    fms_employee_id = fields.Char(
        string='Employee ID',
        copy=False,
        readonly=True,
        index=True,
        tracking=True,
        help='Auto-generated identifier in format: [FarmCode][TypeCode][SequentialNumber] (e.g. FM01T0001, FM03Z5283)',
    )
    new_emp_id = fields.Char(
        string='New Employee ID',
        compute='_compute_new_emp_id',
        store=True,
        readonly=False,
        copy=False,
        index=True,
        tracking=True,
        help='Auto-formatted as [Farm Right Code]-[Employee ID] (e.g. Abiy1-ABY5T0187).',
    )

    @api.depends('fms_employee_id', 'initial_farm_id.right_code')
    def _compute_new_emp_id(self):
        for emp in self:
            rc = (emp.initial_farm_id.right_code or '').strip() if emp.initial_farm_id else ''
            eid = (emp.fms_employee_id or '').strip()
            if rc and eid:
                emp.new_emp_id = f"{rc}-{eid}"
            elif eid:
                emp.new_emp_id = eid
            else:
                emp.new_emp_id = False

    # Relational management linkages
    managed_farm_ids = fields.One2many(
        'farm.farm',
        'manager_id',
        string='Managed Farms',
    )
    managed_sub_farm_ids = fields.One2many(
        'farm.sub.farm',
        'manager_id',
        string='Managed Sub Farms',
    )
    managed_sub_unit_ids = fields.One2many(
        'farm.sub.unit',
        'manager_id',
        string='Managed Sub Units',
    )
    supervised_block_ids = fields.One2many(
        'farm.block',
        'supervisor_id',
        string='Supervised Blocks',
    )

    # Transfer & Assignment History
    transfer_history_ids = fields.One2many(
        'farm.employee.transfer',
        'employee_id',
        string='Transfer & Assignment History',
    )

    # Family Members
    family_member_ids = fields.One2many(
        'hr.employee.family.member',
        'employee_id',
        string='Family Members',
    )


    # Work Entries & Productivity Tracking
    work_entry_ids = fields.One2many(
        'farm.work.entry',
        'employee_id',
        string='Work Entries',
    )
    work_entry_count = fields.Integer(
        string='Work Entries Count',
        compute='_compute_work_entry_stats',
    )
    total_earned_amount = fields.Float(
        string='Total Earnings (Birr)',
        compute='_compute_work_entry_stats',
        digits=(16, 2),
    )
    unpaid_work_entry_count = fields.Integer(
        string='Unpaid Work Entries',
        compute='_compute_work_entry_stats',
    )
    unpaid_work_entry_amount = fields.Float(
        string='Unpaid Earnings (Birr)',
        compute='_compute_work_entry_stats',
        digits=(16, 2),
    )
    paid_work_entry_amount = fields.Float(
        string='Paid Earnings (Birr)',
        compute='_compute_work_entry_stats',
        digits=(16, 2),
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        related='company_id.currency_id',
    )

    salary_matrix_id = fields.Many2one(
        'hr.salary.matrix',
        related='contract_id.salary_matrix_id',
        string='Salary Scale Sheet',
        readonly=True,
        store=True,
    )
    salary_matrix_type = fields.Selection(
        related='contract_id.salary_matrix_type',
        string='Salary Scale Category',
        readonly=True,
        store=True,
    )
    salary_grade = fields.Selection(
        related='contract_id.salary_grade',
        string='Salary Grade (ደረጃ)',
        readonly=True,
        store=True,
    )
    salary_level = fields.Selection(
        related='contract_id.salary_level',
        string='Salary Step / Level',
        readonly=True,
        store=True,
    )
    matrix_basic_wage = fields.Float(
        related='contract_id.matrix_basic_wage',
        string='Matrix Basic Wage (Birr)',
        readonly=True,
        store=True,
        digits=(16, 2),
    )

    # Employee Age & Mandatory Date of Birth (Minimum Legal Age: 18)
    birthday = fields.Date(
        string='Date of Birth',
        tracking=True,
        help='Mandatory Date of Birth. Minimum legal employment age is 18 years.',
    )
    birthday_ec = fields.Char(
        string='Date of Birth (EC)',
        compute='_compute_birthday_ec',
        inverse='_inverse_birthday_ec',
        help='Ethiopian Calendar Date of Birth in DD/MM/YYYY format (e.g. 14/05/1979).',
    )

    @staticmethod
    def _gc_to_ec_str(gc_date):
        if not gc_date:
            return ''
        y, m, d = gc_date.year, gc_date.month, gc_date.day
        a = (14 - m) // 12
        yy = y + 4800 - a
        mm = m + 12 * a - 3
        jdn = d + ((153 * mm + 2) // 5) + 365 * yy + (yy // 4) - (yy // 100) + (yy // 400) - 32045
        r = (jdn - 1723856) % 1461
        n = (r % 365) + 365 * (r // 1460)
        ec_year = 4 * ((jdn - 1723856) // 1461) + (r // 365) - (r // 1460)
        ec_month = (n // 30) + 1
        ec_day = (n % 30) + 1
        return f"{ec_day:02d}/{ec_month:02d}/{ec_year:04d}"

    @staticmethod
    def _ec_str_to_gc(ec_str):
        if not ec_str:
            return False
        s = ec_str.strip().replace('-', '/')
        parts = s.split('/')
        if len(parts) != 3:
            return False
        try:
            p0, p1, p2 = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            return False
        if p0 > 1900:
            ec_year, ec_month, ec_day = p0, p1, p2
        else:
            ec_day, ec_month, ec_year = p0, p1, p2
        if not (1 <= ec_month <= 13 and 1 <= ec_day <= 30):
            return False
        jdn = 1723856 + 365 + 365 * (ec_year - 1) + (ec_year // 4) + 30 * ec_month + ec_day - 31
        a = jdn + 32044
        b = (4 * a + 3) // 146097
        c = a - (146097 * b) // 4
        d = (4 * c + 3) // 1461
        e = c - (1461 * d) // 4
        m = (5 * e + 2) // 153
        day = e - (153 * m + 2) // 5 + 1
        month = m + 3 - 12 * (m // 10)
        year = 100 * b + d - 4800 + (m // 10)
        return fields.Date.to_date(f"{year:04d}-{month:02d}-{day:02d}")

    @api.depends('birthday')
    def _compute_birthday_ec(self):
        for emp in self:
            emp.birthday_ec = self._gc_to_ec_str(emp.birthday)

    def _inverse_birthday_ec(self):
        for emp in self:
            gc = self._ec_str_to_gc(emp.birthday_ec)
            if gc:
                emp.birthday = gc

    @api.onchange('birthday_ec')
    def _onchange_birthday_ec(self):
        if self.birthday_ec:
            gc = self._ec_str_to_gc(self.birthday_ec)
            if gc:
                self.birthday = gc
    age = fields.Integer(
        string='Age',
        compute='_compute_employee_age',
        store=True,
        help='Calculated age in years from Date of Birth.',
    )
    age_group = fields.Selection([
        ('under_20', 'Under 20'),
        ('20_29', '20 - 29 Years'),
        ('30_39', '30 - 39 Years'),
        ('40_49', '40 - 49 Years'),
        ('50_59', '50 - 59 Years'),
        ('60_plus', '60+ Years'),
        ('unspecified', 'Unspecified'),
    ], string='Age Group', compute='_compute_employee_age', store=True, index=True,
       help='Categorical age grouping for reporting, analytics, and cross-tabulation.')

    # Contract Status for multi-dimensional reporting and cross-checking
    contract_status = fields.Selection([
        ('open', 'Running'),
        ('draft', 'New / Draft'),
        ('close', 'Expired'),
        ('cancel', 'Cancelled'),
        ('none', 'No Contract'),
    ], string='Contract Status', compute='_compute_contract_status', store=True, index=True,
       help='Current contract status for real-time reporting and cross-checking.')

    has_medical_certificate = fields.Boolean(
        string='Medical Check / Certificate (የህክምና ማስረጃ)',
        default=False,
        tracking=True,
        help='Mandatory confirmation that the employee has undergone required medical examination and submitted a valid medical certificate.',
    )

    def _auto_init(self):
        try:
            self.env.cr.execute("""
                ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS age_group VARCHAR;
                ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS contract_status VARCHAR;
            """)
        except Exception as e:
            _logger.warning("HrEmployee._auto_init() column creation warning: %s", e)
        return super()._auto_init()

    @api.model
    def _register_hook(self):
        super()._register_hook()
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute("""
                    ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS age_group VARCHAR;
                    ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS contract_status VARCHAR;
                """)
        except Exception as e:
            _logger.warning("HrEmployee._register_hook() column creation warning: %s", e)

    def init(self):
        super().init()
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute("""
                    ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS age_group VARCHAR;
                    ALTER TABLE hr_employee ADD COLUMN IF NOT EXISTS contract_status VARCHAR;

                    UPDATE hr_employee 
                    SET has_medical_certificate = true 
                    WHERE has_medical_certificate IS NULL;

                    UPDATE hr_employee
                    SET employment_term = 'permanent'
                    WHERE farm_employee_type IN ('head_office', 'permanent', 'cpw') AND employment_term IS NULL;

                    UPDATE hr_employee
                    SET age_group = CASE
                        WHEN birthday IS NULL THEN 'unspecified'
                        WHEN age < 20 THEN 'under_20'
                        WHEN age BETWEEN 20 AND 29 THEN '20_29'
                        WHEN age BETWEEN 30 AND 39 THEN '30_39'
                        WHEN age BETWEEN 40 AND 49 THEN '40_49'
                        WHEN age BETWEEN 50 AND 59 THEN '50_59'
                        ELSE '60_plus'
                    END
                    WHERE age_group IS NULL;

                    UPDATE hr_employee e
                    SET contract_status = COALESCE(
                        (SELECT c.state FROM hr_contract c WHERE c.id = e.contract_id),
                        (SELECT c.state FROM hr_contract c WHERE c.employee_id = e.id AND c.state = 'open' LIMIT 1),
                        (SELECT c.state FROM hr_contract c WHERE c.employee_id = e.id ORDER BY c.date_start DESC NULLS LAST, c.id DESC LIMIT 1),
                        'none'
                    )
                    WHERE e.contract_status IS NULL;
                """)
        except Exception as e:
            _logger.warning("HrEmployee.init() warning: %s", e)

    @api.depends('birthday')
    def _compute_employee_age(self):
        today = fields.Date.today()
        for emp in self:
            if emp.birthday:
                d_birth = emp.birthday
                age = today.year - d_birth.year - ((today.month, today.day) < (d_birth.month, d_birth.day))
                age = max(0, age)
                emp.age = age
                if age < 20:
                    emp.age_group = 'under_20'
                elif 20 <= age <= 29:
                    emp.age_group = '20_29'
                elif 30 <= age <= 39:
                    emp.age_group = '30_39'
                elif 40 <= age <= 49:
                    emp.age_group = '40_49'
                elif 50 <= age <= 59:
                    emp.age_group = '50_59'
                else:
                    emp.age_group = '60_plus'
            else:
                emp.age = 0
                emp.age_group = 'unspecified'

    @api.depends('contract_id', 'contract_id.state', 'contract_ids.state')
    def _compute_contract_status(self):
        for emp in self:
            if emp.contract_id and emp.contract_id.state:
                emp.contract_status = emp.contract_id.state
            elif emp.contract_ids:
                open_contracts = emp.contract_ids.filtered(lambda c: c.state == 'open')
                if open_contracts:
                    emp.contract_status = 'open'
                else:
                    sorted_contracts = emp.contract_ids.sorted(lambda c: c.date_start or fields.Date.min, reverse=True)
                    emp.contract_status = sorted_contracts[0].state or 'draft'
            else:
                emp.contract_status = 'none'

    @api.constrains('has_medical_certificate')
    def _check_medical_certificate(self):
        for emp in self:
            # Skip check when creating employee from recruitment applicant, candidate, or batch import
            has_candidate = getattr(emp, 'candidate_id', False)
            if has_candidate or self.env.context.get('active_model') in ('hr.applicant', 'hr.candidate') or self.env.context.get('default_candidate_id') or self.env.context.get('import_file'):
                continue
            if not emp.has_medical_certificate:
                raise ValidationError(_(
                    "❌ Medical Check / Certificate Mandatory!\n\n"
                    "Employee '%s' cannot be registered without confirming their medical check / certificate.\n"
                    "Please verify that the employee has passed the medical examination and check the Medical Certificate box."
                ) % (emp.name or 'New Employee'))

    @api.constrains('birthday')
    def _check_employee_minimum_age(self):
        today = fields.Date.today()
        for emp in self:
            if not emp.birthday:
                # Allow employee record creation from recruitment candidate or batch import so HR can complete profile onboarding
                has_candidate = getattr(emp, 'candidate_id', False)
                if has_candidate or self.env.context.get('active_model') in ('hr.applicant', 'hr.candidate') or self.env.context.get('default_candidate_id') or self.env.context.get('import_file'):
                    continue
                raise ValidationError(_("Date of Birth is mandatory for employee registration."))
            d_birth = emp.birthday
            if d_birth > today:
                raise ValidationError(_("Date of Birth cannot be in the future for employee '%s'.") % (emp.name or ''))
            age = today.year - d_birth.year - ((today.month, today.day) < (d_birth.month, d_birth.day))
            if age < 18:
                raise ValidationError(_(
                    "❌ Underage Employee Registration Prohibited!\n\n"
                    "Employee '%s' is only %d years old (Date of Birth: %s).\n"
                    "The minimum legal employment age is 18 years or above."
                ) % (emp.name or 'New Employee', age, emp.birthday))

    @api.constrains('farm_employee_type')
    def _check_farm_employee_type_access(self):
        for emp in self:
            if not emp.farm_employee_type:
                raise ValidationError(_("❌ Employee Classification is required. Please select a valid classification."))
            if self.env.su:
                continue
            # Self-profile update bypass
            if emp.user_id == self.env.user and not self.env.user.has_group('hr.group_hr_user'):
                continue
            allowed = self.env.user._get_allowed_farm_employee_types()
            if allowed and emp.farm_employee_type not in allowed:
                type_label = dict(self._fields['farm_employee_type'].selection).get(
                    emp.farm_employee_type, emp.farm_employee_type
                )
                raise ValidationError(_(
                    "❌ Access Denied: You do not have permission to manage '%s' employees.\n\n"
                    "Your permitted employee classifications are restricted by your security group settings. "
                    "Please contact your administrator to grant access to this classification."
                ) % type_label)

    @api.onchange('birthday')
    def _onchange_birthday_check(self):
        if self.birthday:
            today = fields.Date.today()
            d_birth = self.birthday
            if d_birth > today:
                return {
                    'warning': {
                        'title': _("Invalid Date of Birth"),
                        'message': _("Date of Birth cannot be in the future."),
                        'type': 'notification',
                    }
                }
            age = today.year - d_birth.year - ((today.month, today.day) < (d_birth.month, d_birth.day))
            self.age = max(0, age)
            if age < 18:
                return {
                    'warning': {
                        'title': _("Underage Employee Alert (Age: %d)") % age,
                        'message': _("⚠️ This employee is %d years old (< 18). Registration is legally prohibited and will be rejected upon saving.") % age,
                        'type': 'notification',
                    }
                }



    # Current Assignment from Latest Active Transfer
    current_transfer_id = fields.Many2one(
        'farm.employee.transfer',
        string='Current Active Transfer',
        compute='_compute_current_transfer',
        store=True,
    )
    current_farm_id = fields.Many2one(
        'farm.farm',
        string='Current Farm',
        compute='_compute_current_location',
        store=True,
        readonly=True,
    )
    current_sub_farm_id = fields.Many2one(
        'farm.sub.farm',
        string='Current Sub Farm',
        compute='_compute_current_location',
        store=True,
        readonly=True,
    )
    current_sub_unit_id = fields.Many2one(
        'farm.sub.unit',
        string='Current Sub Unit',
        compute='_compute_current_location',
        store=True,
        readonly=True,
    )
    current_block_id = fields.Many2one(
        'farm.block',
        string='Current Block',
        compute='_compute_current_location',
        store=True,
        readonly=True,
    )

    # Computed Counts & Visibility Flags
    managed_farm_count = fields.Integer(
        string='Managed Farms Count',
        compute='_compute_farm_counts',
    )
    transfer_count = fields.Integer(
        string='Transfers Count',
        compute='_compute_farm_counts',
    )

    has_farm_management_scope = fields.Boolean(
        string='Has Farm Management Scope',
        compute='_compute_farm_counts',
    )
    has_block_supervision_scope = fields.Boolean(
        string='Has Block Supervision Scope',
        compute='_compute_farm_counts',
    )
    has_management_role = fields.Boolean(
        string='Has Management Role',
        compute='_compute_farm_counts',
    )
    has_transfer_history = fields.Boolean(
        string='Has Transfer History',
        compute='_compute_farm_counts',
    )
    has_any_farm_assignment = fields.Boolean(
        string='Has Any Farm Assignment',
        compute='_compute_farm_counts',
    )

    # Hierarchical Placement Breakdown
    farm_structure_hierarchy_display = fields.Html(
        string='Farm Structure & Assignments',
        compute='_compute_farm_hierarchy_display',
        sanitize=False,
    )

    # Cascading Location Onchanges
    @api.onchange('initial_farm_id')
    def _onchange_initial_farm_id(self):
        if self.initial_sub_farm_id and self.initial_sub_farm_id.farm_id != self.initial_farm_id:
            self.initial_sub_farm_id = False
            self.initial_sub_unit_id = False
            self.initial_block_id = False
        elif self.initial_sub_unit_id and self.initial_sub_unit_id.farm_id != self.initial_farm_id:
            self.initial_sub_unit_id = False
            self.initial_block_id = False
        elif self.initial_block_id and self.initial_block_id.farm_id != self.initial_farm_id:
            self.initial_block_id = False
        self._update_preview_id()

    @api.onchange('initial_sub_farm_id')
    def _onchange_initial_sub_farm_id(self):
        if self.initial_sub_farm_id:
            self.initial_farm_id = self.initial_sub_farm_id.farm_id
            if self.initial_sub_unit_id and self.initial_sub_unit_id.sub_farm_id != self.initial_sub_farm_id:
                self.initial_sub_unit_id = False
                self.initial_block_id = False
            elif self.initial_block_id and self.initial_block_id.sub_farm_id != self.initial_sub_farm_id:
                self.initial_block_id = False
        self._update_preview_id()

    @api.onchange('initial_sub_unit_id')
    def _onchange_initial_sub_unit_id(self):
        if self.initial_sub_unit_id:
            self.initial_sub_farm_id = self.initial_sub_unit_id.sub_farm_id
            self.initial_farm_id = self.initial_sub_unit_id.farm_id
            if self.initial_block_id and self.initial_block_id.sub_unit_id != self.initial_sub_unit_id:
                self.initial_block_id = False
        self._update_preview_id()

    @api.onchange('initial_block_id')
    def _onchange_initial_block_id(self):
        if self.initial_block_id:
            self.initial_sub_unit_id = self.initial_block_id.sub_unit_id
            self.initial_sub_farm_id = self.initial_block_id.sub_farm_id
            self.initial_farm_id = self.initial_block_id.farm_id
        self._update_preview_id()

    @api.onchange('farm_employee_type')
    def _onchange_farm_employee_type(self):
        if self.farm_employee_type in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
            self.initial_farm_id = False
            self.initial_sub_farm_id = False
            self.initial_sub_unit_id = False
            self.initial_block_id = False
        if self.farm_employee_type not in ('head_office', 'permanent', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
            self.employment_term = False
        elif not self.employment_term:
            self.employment_term = 'permanent'
        self._update_preview_id()

    def _update_preview_id(self):
        if self.farm_employee_type in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
            new_id = self._generate_farm_employee_id(False, self.farm_employee_type)
            self.fms_employee_id = new_id
            self.employee_code = new_id
            self.barcode = new_id
        else:
            farm = self.initial_farm_id or self.current_farm_id
            if farm and self.farm_employee_type:
                new_id = self._generate_farm_employee_id(farm, self.farm_employee_type)
                self.fms_employee_id = new_id
                self.employee_code = new_id
                self.barcode = new_id

    def generate_random_barcode(self):
        """Overrides barcode generation to ensure Badge ID is always identical to Farm ID / Employee ID."""
        for employee in self:
            if employee.fms_employee_id:
                employee.barcode = employee.fms_employee_id
            else:
                farm = employee.initial_farm_id or employee.current_farm_id
                new_id = employee._generate_farm_employee_id(farm, employee.farm_employee_type)
                employee.fms_employee_id = new_id
                employee.employee_code = new_id
                employee.barcode = new_id

    def _generate_farm_employee_id(self, farm, emp_type, taken_codes=None):
        """Generates sequential ID:
        - Head Office Staff: HQ001, HQ002, HQ003...
        - CPW Staff: CPW001, CPW002, CPW003...
        - Jimma Head Office Staff: JHO001, JHO002, JHO003...
        - Bebeka Head Office Staff: BHO001, BHO002, BHO003...
        - Farm Employees: [FarmCode][TypeCode][SequentialNumber] e.g. FM01T0001, FM01P0001, FM01Z0001.
        Supports in-memory tracking via taken_codes for batch imports and multi-create.
        """
        if emp_type == 'head_office':
            prefix = 'HQ'
            digits = 3
        elif emp_type == 'cpw':
            prefix = 'CPW'
            digits = 3
        elif emp_type == 'jimma_head_office':
            prefix = 'JHO'
            digits = 3
        elif emp_type == 'bebeka_head_office':
            prefix = 'BHO'
            digits = 3
        else:
            type_map = {'permanent': 'P', 'temporary': 'T', 'zemach': 'Z'}
            type_code = type_map.get(emp_type or 'temporary', 'T')
            if farm:
                farm_code = farm.code or (farm.name[:4].upper() if farm.name else 'FM01')
            else:
                default_farm = self.env['farm.farm'].search([], limit=1)
                farm_code = (default_farm.code or default_farm.name[:4].upper()) if default_farm else 'FM01'

            prefix = f"{farm_code}{type_code}"
            digits = 4

        # Search existing codes in DB across fms_employee_id, barcode, and employee_code
        self.env.cr.execute("""
            SELECT fms_employee_id, barcode, employee_code
            FROM hr_employee
            WHERE (fms_employee_id LIKE %s OR barcode LIKE %s OR employee_code LIKE %s)
        """, (f"{prefix}%", f"{prefix}%", f"{prefix}%"))
        rows = self.env.cr.fetchall()

        max_num = 0
        for r in rows:
            for code in r:
                if code and str(code).startswith(prefix):
                    num_part = str(code)[len(prefix):]
                    if num_part.isdigit():
                        val = int(num_part)
                        if val > max_num:
                            max_num = val

        # Also consider any already allocated codes in the current batch
        if taken_codes:
            for code in taken_codes:
                if code and str(code).startswith(prefix):
                    num_part = str(code)[len(prefix):]
                    if num_part.isdigit():
                        val = int(num_part)
                        if val > max_num:
                            max_num = val

        next_num = max_num + 1
        fmt = f"{{prefix}}{{num:0{digits}d}}"
        candidate = fmt.format(prefix=prefix, num=next_num)
        while taken_codes and candidate in taken_codes:
            next_num += 1
            candidate = fmt.format(prefix=prefix, num=next_num)

        if taken_codes is not None:
            taken_codes.add(candidate)

        return candidate

    def _prepare_resource_values(self, vals, tz):
        # Guarantee that 'name' exists in vals so Odoo core hr_employee's vals.pop('name') never raises KeyError
        if 'name' not in vals:
            vals['name'] = vals.get('employee_code') or vals.get('fms_employee_id') or _('Employee')
        return super()._prepare_resource_values(vals, tz)

    @api.model
    def _load_records_create(self, vals_list):
        # Shallow copy each vals dict to shield caller data_list from in-place mutations (e.g. popping 'name' or setting 'resource_id').
        # If the batch import encounters a savepoint rollback, load() can cleanly retry row-by-row with intact records.
        safe_vals_list = [dict(v) for v in vals_list]
        return super()._load_records_create(safe_vals_list)

    @api.model_create_multi
    def create(self, vals_list):
        taken_codes = set()
        # Collect any explicit codes provided across vals_list so we never collide with them
        for v in vals_list:
            for field_name in ('fms_employee_id', 'barcode', 'employee_code'):
                val = v.get(field_name)
                if val:
                    taken_codes.add(str(val).strip())

        for vals in vals_list:
            # If resource_id was set (e.g. mutated by a previous failed attempt in base_import.load)
            # but the underlying resource.resource record was rolled back, remove it so ResourceMixin creates a fresh one.
            if vals.get('resource_id') and not self.env['resource.resource'].browse(vals['resource_id']).exists():
                vals.pop('resource_id', None)

            # Ensure mandatory NOT NULL database fields have defaults if empty in import
            if not vals.get('marital'):
                vals['marital'] = 'single'
            if not vals.get('employee_type'):
                vals['employee_type'] = 'employee'
            if not vals.get('distance_home_work_unit'):
                vals['distance_home_work_unit'] = 'kilometers'

            # When creating employee from recruitment or batch import, medical clearance default is applied
            if self.env.context.get('import_file') or vals.get('candidate_id') or self.env.context.get('active_model') in ('hr.applicant', 'hr.candidate') or self.env.context.get('default_candidate_id'):
                vals.setdefault('has_medical_certificate', True)

            emp_type = vals.get('farm_employee_type', 'temporary')
            vals['farm_employee_type'] = emp_type
            if emp_type in ('head_office', 'permanent', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                vals.setdefault('employment_term', 'permanent')
            else:
                vals['employment_term'] = False

            if emp_type in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                vals['initial_farm_id'] = False
                vals['initial_sub_farm_id'] = False
                vals['initial_sub_unit_id'] = False
                vals['initial_block_id'] = False

                cur_id = vals.get('fms_employee_id')
                if not cur_id or '_' in str(cur_id):
                    new_id = self._generate_farm_employee_id(False, emp_type, taken_codes=taken_codes)
                    vals['fms_employee_id'] = new_id
                    if not vals.get('employee_code'):
                        vals['employee_code'] = new_id
                    if not vals.get('barcode'):
                        vals['barcode'] = new_id
                else:
                    cur_str = str(cur_id).strip()
                    taken_codes.add(cur_str)
                    if not vals.get('employee_code'):
                        vals['employee_code'] = cur_str
                    if not vals.get('barcode'):
                        vals['barcode'] = cur_str
            else:
                # Cascade hierarchy from initial_sub_unit_id if provided
                sub_unit_id = vals.get('initial_sub_unit_id')
                if sub_unit_id:
                    sub_unit = self.env['farm.sub.unit'].browse(sub_unit_id)
                    if sub_unit:
                        if not vals.get('initial_sub_farm_id') and sub_unit.sub_farm_id:
                            vals['initial_sub_farm_id'] = sub_unit.sub_farm_id.id
                        if not vals.get('initial_farm_id') and sub_unit.farm_id:
                            vals['initial_farm_id'] = sub_unit.farm_id.id

                # Cascade hierarchy from initial_sub_farm_id if provided
                sub_farm_id = vals.get('initial_sub_farm_id')
                if sub_farm_id and not vals.get('initial_farm_id'):
                    sub_farm = self.env['farm.sub.farm'].browse(sub_farm_id)
                    if sub_farm and sub_farm.farm_id:
                        vals['initial_farm_id'] = sub_farm.farm_id.id

                farm_id = vals.get('initial_farm_id')
                farm = self.env['farm.farm'].browse(farm_id) if farm_id else self.env['farm.farm'].search([], limit=1)

                cur_id = vals.get('fms_employee_id')
                if not cur_id or '_' in str(cur_id):
                    new_id = self._generate_farm_employee_id(farm, emp_type, taken_codes=taken_codes)
                    vals['fms_employee_id'] = new_id
                    if not vals.get('employee_code'):
                        vals['employee_code'] = new_id
                    if not vals.get('barcode'):
                        vals['barcode'] = new_id
                else:
                    cur_str = str(cur_id).strip()
                    taken_codes.add(cur_str)
                    if not vals.get('employee_code'):
                        vals['employee_code'] = cur_str
                    if not vals.get('barcode'):
                        vals['barcode'] = cur_str

            if vals.get('fms_employee_id') and not vals.get('barcode'):
                vals['barcode'] = vals['fms_employee_id']
            if vals.get('barcode'):
                taken_codes.add(str(vals['barcode']).strip())

        employees = super().create(vals_list)

        # Auto-create initial transfer record & sync sub unit field workers for farm employees
        for emp in employees:
            if emp.farm_employee_type not in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                if emp.initial_farm_id and not emp.transfer_history_ids:
                    self.env['farm.employee.transfer'].create({
                        'employee_id': emp.id,
                        'farm_id': emp.initial_farm_id.id,
                        'sub_farm_id': emp.initial_sub_farm_id.id if emp.initial_sub_farm_id else False,
                        'sub_unit_id': emp.initial_sub_unit_id.id if emp.initial_sub_unit_id else False,
                        'block_id': emp.initial_block_id.id if emp.initial_block_id else False,
                        'transfer_date': fields.Date.today(),
                        'notes': _('Initial baseline placement upon employee registration'),
                    })
                emp._sync_sub_unit_assignment()
        return employees

    def write(self, vals):
        if 'farm_employee_type' in vals:
            if vals['farm_employee_type'] in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                vals['initial_farm_id'] = False
                vals['initial_sub_farm_id'] = False
                vals['initial_sub_unit_id'] = False
                vals['initial_block_id'] = False
            if vals['farm_employee_type'] not in ('head_office', 'permanent', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                vals['employment_term'] = False
            elif 'employment_term' not in vals:
                for emp in self:
                    if not emp.employment_term:
                        vals['employment_term'] = 'permanent'
                        break

        # Cascade hierarchy if initial_sub_unit_id or initial_sub_farm_id is modified
        if 'initial_sub_unit_id' in vals and vals['initial_sub_unit_id']:
            sub_unit = self.env['farm.sub.unit'].browse(vals['initial_sub_unit_id'])
            if sub_unit:
                if sub_unit.sub_farm_id and 'initial_sub_farm_id' not in vals:
                    vals['initial_sub_farm_id'] = sub_unit.sub_farm_id.id
                if sub_unit.farm_id and 'initial_farm_id' not in vals:
                    vals['initial_farm_id'] = sub_unit.farm_id.id
        elif 'initial_sub_farm_id' in vals and vals['initial_sub_farm_id']:
            sub_farm = self.env['farm.sub.farm'].browse(vals['initial_sub_farm_id'])
            if sub_farm and sub_farm.farm_id and 'initial_farm_id' not in vals:
                vals['initial_farm_id'] = sub_farm.farm_id.id

        if 'farm_employee_type' in vals or 'initial_farm_id' in vals or 'initial_sub_unit_id' in vals:
            if len(self) > 1:
                taken_codes = set()
                res = True
                for employee in self:
                    emp_vals = dict(vals)
                    new_type = emp_vals.get('farm_employee_type', employee.farm_employee_type)
                    if new_type in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                        farm_id = False
                        new_farm = False
                    else:
                        farm_id = emp_vals.get('initial_farm_id', employee.initial_farm_id.id if employee.initial_farm_id else False)
                        new_farm = self.env['farm.farm'].browse(farm_id) if farm_id else (employee.current_farm_id or employee.initial_farm_id)

                    if new_type != employee.farm_employee_type or (farm_id and farm_id != (employee.initial_farm_id.id if employee.initial_farm_id else False)) or not employee.fms_employee_id:
                        new_id = employee._generate_farm_employee_id(new_farm, new_type, taken_codes=taken_codes)
                        emp_vals['fms_employee_id'] = new_id
                        emp_vals['employee_code'] = new_id
                        emp_vals['barcode'] = new_id
                    elif emp_vals.get('fms_employee_id') and not emp_vals.get('barcode'):
                        emp_vals['barcode'] = emp_vals['fms_employee_id']

                    res = super(HrEmployee, employee).write(emp_vals) and res

                if 'initial_sub_unit_id' in vals or 'initial_farm_id' in vals or 'farm_employee_type' in vals:
                    for emp in self:
                        emp._sync_sub_unit_assignment()
                return res
            else:
                for employee in self:
                    new_type = vals.get('farm_employee_type', employee.farm_employee_type)
                    if new_type in ('head_office', 'cpw', 'jimma_head_office', 'bebeka_head_office'):
                        farm_id = False
                        new_farm = False
                    else:
                        farm_id = vals.get('initial_farm_id', employee.initial_farm_id.id if employee.initial_farm_id else False)
                        new_farm = self.env['farm.farm'].browse(farm_id) if farm_id else (employee.current_farm_id or employee.initial_farm_id)

                    if new_type != employee.farm_employee_type or (farm_id and farm_id != (employee.initial_farm_id.id if employee.initial_farm_id else False)) or not employee.fms_employee_id:
                        new_id = employee._generate_farm_employee_id(new_farm, new_type)
                        vals['fms_employee_id'] = new_id
                        vals['employee_code'] = new_id
                        vals['barcode'] = new_id

        if vals.get('fms_employee_id') and not vals.get('barcode'):
            vals['barcode'] = vals['fms_employee_id']

        res = super().write(vals)

        if 'initial_sub_unit_id' in vals or 'initial_farm_id' in vals or 'farm_employee_type' in vals:
            for emp in self:
                emp._sync_sub_unit_assignment()

        return res



    def _sync_sub_unit_assignment(self):
        """Ensures the employee is added to their assigned sub unit's worker list."""
        if self.env.context.get('skip_sub_unit_sync'):
            return
        for emp in self:
            if emp.initial_sub_unit_id:
                # Add to new sub unit if not already present
                if emp not in emp.initial_sub_unit_id.assigned_employee_ids:
                    emp.initial_sub_unit_id.with_context(skip_sub_unit_sync=True).assigned_employee_ids = [(4, emp.id)]
                # Remove from any other sub units
                other_units = self.env['farm.sub.unit'].search([
                    ('id', '!=', emp.initial_sub_unit_id.id),
                    ('assigned_employee_ids', 'in', [emp.id])
                ])
                for ou in other_units:
                    ou.with_context(skip_sub_unit_sync=True).assigned_employee_ids = [(3, emp.id)]
            elif 'initial_sub_unit_id' in self.env.context:
                # Removed from sub unit
                other_units = self.env['farm.sub.unit'].search([
                    ('assigned_employee_ids', 'in', [emp.id])
                ])
                for ou in other_units:
                    ou.with_context(skip_sub_unit_sync=True).assigned_employee_ids = [(3, emp.id)]


    @api.depends('work_entry_ids', 'work_entry_ids.total_amount', 'work_entry_ids.state', 'work_entry_ids.payment_status')
    def _compute_work_entry_stats(self):
        from odoo.tools import sql
        if not sql.table_exists(self.env.cr, 'farm_work_entry'):
            for employee in self:
                employee.work_entry_count = 0
                employee.total_earned_amount = 0.0
                employee.unpaid_work_entry_count = 0
                employee.unpaid_work_entry_amount = 0.0
                employee.paid_work_entry_amount = 0.0
            return

        for employee in self:
            entries = employee.work_entry_ids.filtered(lambda e: e.state != 'cancelled')
            employee.work_entry_count = len(entries)
            employee.total_earned_amount = sum(entries.mapped('total_amount'))
            unpaid = entries.filtered(lambda e: e.payment_status == 'unpaid' and e.state in ('confirmed', 'approved'))
            employee.unpaid_work_entry_count = len(unpaid)
            employee.unpaid_work_entry_amount = sum(unpaid.mapped('total_amount'))
            paid = entries.filtered(lambda e: e.payment_status == 'paid')
            employee.paid_work_entry_amount = sum(paid.mapped('total_amount'))

    @api.depends('transfer_history_ids', 'transfer_history_ids.moving_date', 'transfer_history_ids.transfer_date')
    def _compute_current_transfer(self):
        from odoo.tools import sql
        if not sql.table_exists(self.env.cr, 'farm_employee_transfer'):
            for employee in self:
                employee.current_transfer_id = False
            return

        for employee in self:
            # Active transfer is the latest transfer where moving_date is False
            active_transfers = employee.transfer_history_ids.filtered(lambda t: not t.moving_date)
            if active_transfers:
                employee.current_transfer_id = active_transfers[0]
            elif employee.transfer_history_ids:
                employee.current_transfer_id = employee.transfer_history_ids[0]
            else:
                employee.current_transfer_id = False

    @api.depends('current_transfer_id', 'initial_farm_id', 'initial_sub_farm_id', 'initial_sub_unit_id', 'initial_block_id')
    def _compute_current_location(self):
        for employee in self:
            curr = employee.current_transfer_id
            if curr and not curr.moving_date:
                employee.current_farm_id = curr.farm_id
                employee.current_sub_farm_id = curr.sub_farm_id
                employee.current_sub_unit_id = curr.sub_unit_id
                employee.current_block_id = curr.block_id
            else:
                employee.current_farm_id = employee.initial_farm_id
                employee.current_sub_farm_id = employee.initial_sub_farm_id
                employee.current_sub_unit_id = employee.initial_sub_unit_id
                employee.current_block_id = employee.initial_block_id

    @api.depends(
        'managed_farm_ids',
        'managed_sub_farm_ids',
        'managed_sub_unit_ids',
        'supervised_block_ids',
        'transfer_history_ids',
    )
    def _compute_farm_counts(self):
        from odoo.tools import sql
        has_farm = sql.table_exists(self.env.cr, 'farm_farm')
        has_sub_farm = sql.table_exists(self.env.cr, 'farm_sub_farm')
        has_sub_unit = sql.table_exists(self.env.cr, 'farm_sub_unit')
        has_block = sql.table_exists(self.env.cr, 'farm_block')
        has_transfers = sql.table_exists(self.env.cr, 'farm_employee_transfer')

        for employee in self:
            farm_cnt = len(employee.managed_farm_ids) if has_farm else 0
            sub_farm_cnt = len(employee.managed_sub_farm_ids) if has_sub_farm else 0
            sub_unit_cnt = len(employee.managed_sub_unit_ids) if has_sub_unit else 0
            super_cnt = len(employee.supervised_block_ids) if has_block else 0
            transfer_cnt = len(employee.transfer_history_ids) if has_transfers else 0

            employee.managed_farm_count = farm_cnt
            employee.transfer_count = transfer_cnt

            has_fm = bool(farm_cnt or sub_farm_cnt or sub_unit_cnt)
            has_sup = bool(super_cnt)
            has_transfers_flag = bool(transfer_cnt)

            employee.has_farm_management_scope = has_fm
            employee.has_block_supervision_scope = has_sup
            employee.has_management_role = has_fm or has_sup
            employee.has_transfer_history = has_transfers_flag
            employee.has_any_farm_assignment = has_fm or has_sup or has_transfers_flag

    @api.depends(
        'name',
        'farm_employee_type',
        'fms_employee_id',
        'current_farm_id.name',
        'current_sub_farm_id.name',
        'current_sub_unit_id.name',
        'current_block_id.name',
        'managed_farm_ids.name',
        'managed_sub_farm_ids.name',
        'managed_sub_unit_ids.name',
        'supervised_block_ids.name',
    )
    def _compute_farm_hierarchy_display(self):
        for employee in self:
            items = []
            emp_name = employee.name or _('This Employee')

            # Classification & ID Card
            type_label = dict(self._fields['farm_employee_type'].selection).get(employee.farm_employee_type, 'Temporary')
            if employee.farm_employee_type == 'permanent':
                badge_color = 'primary'
            elif employee.farm_employee_type == 'head_office':
                badge_color = 'success'
            elif employee.farm_employee_type == 'cpw':
                badge_color = 'dark'
            elif employee.farm_employee_type == 'temporary':
                badge_color = 'warning text-dark'
            else:
                badge_color = 'info'
            id_str = employee.fms_employee_id or _('Unassigned')

            items.append(f"""
                <div class="d-flex justify-content-between align-items-center mb-2 p-2 border rounded bg-white shadow-sm">
                    <div>
                        <span class="badge text-bg-{badge_color} me-2"><i class="fa fa-id-badge me-1"></i>{html_escape(type_label)}</span>
                        <span>Employee ID: <strong class="text-primary font-monospace fs-6">{html_escape(id_str)}</strong></span>
                    </div>
                </div>
            """)

            # Current Field Location / Active Assignment
            farm = employee.current_farm_id or employee.initial_farm_id
            sub_farm = employee.current_sub_farm_id or employee.initial_sub_farm_id
            sub_unit = employee.current_sub_unit_id or employee.initial_sub_unit_id
            block = employee.current_block_id or employee.initial_block_id

            if farm or sub_unit:
                su_name = sub_unit.name if sub_unit else _('Unassigned Sub Unit')
                sf_name = sub_farm.name if sub_farm else _('Unassigned Sub Farm')
                farm_name = farm.name if farm else _('Unassigned Farm')
                block_info = f", Block: <strong>{html_escape(block.name)}</strong>" if block else ""
                items.append(f"""
                    <div class="d-flex align-items-center mb-2 p-2 border rounded bg-light border-success">
                        <span class="badge text-bg-success me-2"><i class="fa fa-map-marker me-1"></i>Active Field Assignment</span>
                        <span><strong>{html_escape(emp_name)}</strong> is deployed in Sub Unit <strong>{html_escape(su_name)}</strong>{block_info} of Sub Farm <em>{html_escape(sf_name)}</em> of Farm <em>{html_escape(farm_name)}</em></span>
                    </div>
                """)

            # Management Scopes
            for farm_m in employee.managed_farm_ids:
                items.append(f"""
                    <div class="d-flex align-items-center mb-2 p-2 border rounded bg-light">
                        <span class="badge text-bg-primary me-2"><i class="fa fa-university me-1"></i>Farm Manager</span>
                        <span><strong>{html_escape(emp_name)}</strong> is the <strong>Farm Manager</strong> of <strong>{html_escape(farm_m.name or '')}</strong></span>
                    </div>
                """)

            for sf_m in employee.managed_sub_farm_ids:
                items.append(f"""
                    <div class="d-flex align-items-center mb-2 p-2 border rounded bg-light">
                        <span class="badge text-bg-info me-2"><i class="fa fa-th-large me-1"></i>Sub Farm Manager</span>
                        <span><strong>{html_escape(emp_name)}</strong> is the <strong>Sub Farm Manager</strong> of <strong>{html_escape(sf_m.name or '')}</strong></span>
                    </div>
                """)

            for su_m in employee.managed_sub_unit_ids:
                items.append(f"""
                    <div class="d-flex align-items-center mb-2 p-2 border rounded bg-light">
                        <span class="badge text-bg-success me-2"><i class="fa fa-th me-1"></i>Sub Unit Manager</span>
                        <span><strong>{html_escape(emp_name)}</strong> is the <strong>Sub Unit Manager</strong> of <strong>{html_escape(su_m.name or '')}</strong></span>
                    </div>
                """)

            for blk_m in employee.supervised_block_ids:
                items.append(f"""
                    <div class="d-flex align-items-center mb-2 p-2 border rounded bg-light">
                        <span class="badge text-bg-warning text-dark me-2"><i class="fa fa-shield me-1"></i>Block Supervisor</span>
                        <span><strong>{html_escape(emp_name)}</strong> is the <strong>Supervisor</strong> of Block <strong>{html_escape(blk_m.name or '')}</strong></span>
                    </div>
                """)

            employee.farm_structure_hierarchy_display = Markup("".join(items))

    def action_view_managed_farms(self):
        self.ensure_one()
        return {
            'name': _('Managed Farms: %s', self.name),
            'type': 'ir.actions.act_window',
            'res_model': 'farm.farm',
            'view_mode': 'list,kanban,form',
            'domain': [('manager_id', '=', self.id)],
            'context': {'default_manager_id': self.id},
        }

    def action_view_transfers(self):
        self.ensure_one()
        return {
            'name': _('Transfer History for %s', self.name),
            'type': 'ir.actions.act_window',
            'res_model': 'farm.employee.transfer',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    def action_view_work_entries(self):
        self.ensure_one()
        return {
            'name': _('Work Entries: %s', self.name),
            'type': 'ir.actions.act_window',
            'res_model': 'farm.work.entry',
            'view_mode': 'list,form,pivot,graph',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    def action_view_unpaid_work_entries(self):
        self.ensure_one()
        return {
            'name': _('Unpaid Work Entries: %s', self.name),
            'type': 'ir.actions.act_window',
            'res_model': 'farm.work.entry',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id), ('payment_status', '=', 'unpaid')],
            'context': {'default_employee_id': self.id, 'search_default_unpaid': 1},
        }

    def _get_or_create_farm_contract(self):
        """Ensures an active contract exists for Temporary/Zemach workers to allow seamless payslip computation."""
        self.ensure_one()
        Contract = self.env['hr.contract']
        existing = Contract.search([
            ('employee_id', '=', self.id),
            ('state', 'in', ('open', 'draft', 'close')),
        ], order='date_start desc', limit=1)
        if existing:
            return existing

        struct_type = (
            self.env.ref('farm_management.structure_type_farm_worker', raise_if_not_found=False) or
            self.env.ref('Farm-Management.structure_type_farm_worker', raise_if_not_found=False) or
            self.env.ref('Farm_Management.structure_type_farm_worker', raise_if_not_found=False)
        )
        if not struct_type:
            struct_type = self.env['hr.payroll.structure.type'].search([], limit=1)

        struct = False
        wage = 0.0
        if self.farm_employee_type == 'temporary':
            struct = (
                self.env.ref('farm_management.structure_farm_temporary', raise_if_not_found=False) or
                self.env.ref('Farm-Management.structure_farm_temporary', raise_if_not_found=False) or
                self.env.ref('Farm_Management.structure_farm_temporary', raise_if_not_found=False)
            )
        elif self.farm_employee_type == 'zemach':
            struct = (
                self.env.ref('farm_management.structure_farm_zemach', raise_if_not_found=False) or
                self.env.ref('Farm-Management.structure_farm_zemach', raise_if_not_found=False) or
                self.env.ref('Farm_Management.structure_farm_zemach', raise_if_not_found=False)
            )
        elif self.farm_employee_type in ('permanent', 'head_office', 'cpw'):
            struct = (
                self.env.ref('farm_management.structure_farm_permanent', raise_if_not_found=False) or
                self.env.ref('Farm-Management.structure_farm_permanent', raise_if_not_found=False) or
                self.env.ref('Farm_Management.structure_farm_permanent', raise_if_not_found=False)
            )
            wage = self.matrix_basic_wage or 0.0

        type_name = dict(self._fields['farm_employee_type'].selection).get(self.farm_employee_type, self.farm_employee_type or 'Worker')
        contract_vals = {
            'name': f"Farm Contract - {self.name} ({type_name})",
            'employee_id': self.id,
            'company_id': self.company_id.id,
            'structure_type_id': struct_type.id if struct_type else False,
            'wage': wage,
            'state': 'open',
            'date_start': fields.Date.today(),
        }
        if struct and hasattr(Contract, 'struct_id'):
            contract_vals['struct_id'] = struct.id
        return Contract.create(contract_vals)


class HrEmployeePublic(models.Model):
    _inherit = 'hr.employee.public'

    farm_employee_type = fields.Selection([
        ('head_office', 'Head Office (ዋና መ/ቤት)'),
        ('jimma_head_office', 'Jimma Head Office (የጅማ ዋና መ/ቤት)'),
        ('bebeka_head_office', 'Bebeka Head Office (የበበቃ ዋና መ/ቤት)'),
        ('permanent', 'Farm (የእርሻ)'),
        ('temporary', 'Temporary (ጊዜያዊ)'),
        ('zemach', 'Zemach / Seasonal (ዘመች)'),
        ('cpw', 'CPW'),
    ], string='Employee Classification', readonly=True)
    is_sub_function = fields.Boolean(string='Sub Function', readonly=True)
    current_farm_id = fields.Many2one('farm.farm', string='Current Farm', readonly=True)
    initial_farm_id = fields.Many2one('farm.farm', string='Assigned Farm', readonly=True)

