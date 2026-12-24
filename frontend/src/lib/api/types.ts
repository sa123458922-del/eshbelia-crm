// API types. Everything below `components` is generated from the backend's OpenAPI schema
// by `make openapi` (npm run gen:api) into schema.d.ts: regenerate after changing the API.

import type { components } from "./schema";

type Schemas = components["schemas"];

export type HealthReport = Schemas["HealthReport"];
export type DependencyCheck = Schemas["DependencyCheck"];
export type MetaInfo = Schemas["MetaInfo"];

export type Me = Schemas["MeOut"];
export type TokenResponse = Schemas["TokenResponse"];
export type PasswordChange = Schemas["PasswordChange"];
export type ProfileUpdate = Schemas["ProfileUpdate"];

export type UserOut = Schemas["UserOut"];
export type UserSummary = Schemas["UserSummary"];
export type UserCreate = Schemas["UserCreate"];
export type UserUpdate = Schemas["UserUpdate"];

export type TeamOut = Schemas["TeamOut"];
export type TeamDetail = Schemas["TeamDetail"];
export type TeamCreate = Schemas["TeamCreate"];
export type TeamUpdate = Schemas["TeamUpdate"];

export type AuditLogOut = Schemas["AuditLogOut"];

// Inventory (phase 2)
export type ProjectOut = Schemas["ProjectOut"];
export type ProjectSummary = Schemas["ProjectSummary"];
export type ProjectCreate = Schemas["ProjectCreate"];
export type ProjectUpdate = Schemas["ProjectUpdate"];
export type StatusCounts = Schemas["StatusCounts"];
export type PlotOut = Schemas["PlotOut"];
export type PlotCreate = Schemas["PlotCreate"];
export type PlotUpdate = Schemas["PlotUpdate"];
export type PartnershipOut = Schemas["PartnershipOut"];
export type PartnershipCreate = Schemas["PartnershipCreate"];
export type BuildingBrief = Schemas["BuildingBrief"];
export type BuildingOut = Schemas["BuildingOut"];
export type BuildingCreate = Schemas["BuildingCreate"];
export type BuildingUpdate = Schemas["BuildingUpdate"];
export type FloorOut = Schemas["FloorOut"];
export type UnitOut = Schemas["UnitOut"];
export type UnitListItem = Schemas["UnitListItem"];
export type UnitUpdate = Schemas["UnitUpdate"];
export type UnitTemplate = Schemas["UnitTemplate"];
export type BulkUnitsCreate = Schemas["BulkUnitsCreate"];
export type BulkUnitsResult = Schemas["BulkUnitsResult"];
export type AvailabilityGrid = Schemas["AvailabilityGrid"];
export type GridBuilding = Schemas["GridBuilding"];
export type GridFloor = Schemas["GridFloor"];
export type GridUnit = Schemas["GridUnit"];
export type LandOwnerOut = Schemas["LandOwnerOut"];
export type LandOwnerCreate = Schemas["LandOwnerCreate"];
export type LandOwnerUpdate = Schemas["LandOwnerUpdate"];
export type PriceListOut = Schemas["PriceListOut"];
export type PriceListDetail = Schemas["PriceListDetail"];
export type PriceListItemOut = Schemas["PriceListItemOut"];
export type PricingRules = Schemas["PricingRules-Output"];
export type PricingRulesInput = Schemas["PricingRules-Input"];

// Contacts & leads (Phase 3)
export type PhoneOut = Schemas["PhoneOut"];
export type PhoneNumberOut = Schemas["PhoneNumberOut"];
export type DuplicateMatch = Schemas["DuplicateMatch"];
export type PhoneCheck = Schemas["PhoneCheck"];
export type ContactOut = Schemas["ContactOut"];
export type ContactDetail = Schemas["ContactDetail"];
export type ContactLead = Schemas["ContactLead"];
export type ContactListItem = Schemas["ContactListItem"];
export type ContactCreate = Schemas["ContactCreate"];
export type ContactUpdate = Schemas["ContactUpdate"];
export type MergeResult = Schemas["MergeResult"];
export type LeadListItem = Schemas["LeadListItem"];
export type LeadDetail = Schemas["LeadDetail"];
export type LeadCreate = Schemas["LeadCreate"];
export type LeadUpdate = Schemas["LeadUpdate"];
export type AssigneeOption = Schemas["AssigneeOption"];
export type ApiClientOut = Schemas["ApiClientOut"];
export type ApiClientCreated = Schemas["ApiClientCreated"];
export type SettingOut = Schemas["SettingOut"];

// Pipeline & activities (Phase 4)
export type LostReasonOut = Schemas["LostReasonOut"];
export type LostReasonCreate = Schemas["LostReasonCreate"];
export type LostReasonUpdate = Schemas["LostReasonUpdate"];
export type StageChange = Schemas["StageChange"];
export type Board = Schemas["Board"];
export type BoardColumn = Schemas["BoardColumn"];
export type VisitOut = Schemas["VisitOut"];
export type VisitCreate = Schemas["VisitCreate"];
export type VisitUpdate = Schemas["VisitUpdate"];
export type VisitClose = Schemas["VisitClose"];
export type VisitStatus = Schemas["VisitStatus"];
export type ActivityOut = Schemas["ActivityOut"];
export type ActivityCreate = Schemas["ActivityCreate"];
export type ActivityUpdate = Schemas["ActivityUpdate"];
export type ActivityType = Schemas["ActivityType"];
export type LoggableType = ActivityCreate["type"];
export type CallOutcome = Schemas["CallOutcome"];
export type Direction = Schemas["Direction"];
export type Priority = Schemas["Priority"];
export type TimelineItem = Schemas["TimelineItem"];
export type TimelineKind = TimelineItem["kind"];
export type StageEvent = Schemas["StageEvent"];
export type ChangeEvent = Schemas["ChangeEvent"];

export type PhoneKind = PhoneOut["kind"];
export type LeadSource = LeadListItem["source"];
export type LeadStage = LeadListItem["stage"];
export type Temperature = LeadListItem["temperature"];
export type PaymentMethod = NonNullable<LeadDetail["payment_method"]>;

export const PHONE_KINDS = ["mobile", "whatsapp", "landline"] as const satisfies readonly PhoneKind[];
export const LEAD_SOURCES = [
  "walk_in",
  "phone_call",
  "referral",
  "broker",
  "event",
  "website",
  "whatsapp",
  "facebook_ads",
  "instagram_ads",
] as const satisfies readonly LeadSource[];
export const LEAD_STAGES = [
  "new",
  "contacted",
  "qualified",
  "site_visit",
  "negotiation",
  "reservation",
  "contract",
  "won",
  "lost",
] as const satisfies readonly LeadStage[];
/** Set only by hold/reserve/contract events (PLAN change 5): never dragged in or out. */
export const SYSTEM_STAGES: ReadonlySet<LeadStage> = new Set(["reservation", "contract", "won"]);
export const LOGGABLE_TYPES = ["call", "whatsapp", "meeting", "email", "note", "task"] as const satisfies readonly LoggableType[];
export const CALL_OUTCOMES = ["answered", "no_answer", "busy", "switched_off", "wrong_number"] as const satisfies readonly CallOutcome[];
export const PRIORITIES = ["low", "normal", "high"] as const satisfies readonly Priority[];
export const TEMPERATURES = ["hot", "warm", "cold"] as const satisfies readonly Temperature[];
export const PAYMENT_METHODS = ["cash", "installments", "either"] as const satisfies readonly PaymentMethod[];

export type UnitStatus = UnitOut["status"];
export type UnitType = UnitOut["unit_type"];
export type UnitView = NonNullable<UnitOut["view"]>;
export type Finishing = UnitOut["finishing"];
export type ProjectStatus = ProjectOut["status"];
export type BuildingStatus = BuildingOut["status"];
export type PlotOwnership = PlotOut["ownership"];
export type PriceListStatus = PriceListOut["status"];

/** Grid / legend order: sellable first, then the sale stages, owner share last. */
export const UNIT_STATUSES = [
  "available",
  "on_hold",
  "reserved",
  "contracted",
  "sold",
  "delivered",
  "owner_share",
] as const satisfies readonly UnitStatus[];
export const UNIT_TYPES = [
  "apartment",
  "duplex",
  "penthouse",
  "roof",
  "commercial",
] as const satisfies readonly UnitType[];
export const UNIT_VIEWS = [
  "street",
  "main_road",
  "corner",
  "garden",
  "back",
  "other",
] as const satisfies readonly UnitView[];
export const FINISHINGS = [
  "core_shell",
  "semi_finished",
  "fully_finished",
  "super_lux",
] as const satisfies readonly Finishing[];
export const PROJECT_STATUSES = [
  "planning",
  "under_construction",
  "delivering",
  "delivered",
] as const satisfies readonly ProjectStatus[];
export const BUILDING_STATUSES = [
  "planned",
  "excavation",
  "structure",
  "finishing",
  "delivered",
] as const satisfies readonly BuildingStatus[];

// Holds, reservations, contracts, approvals, documents (Phase 5)
export type HoldOut = Schemas["HoldOut"];
export type HoldCreate = Schemas["HoldCreate"];
export type HoldStatus = HoldOut["status"];
export type ReservationOut = Schemas["ReservationOut"];
export type ReservationCreate = Schemas["ReservationCreate"];
export type ReservationUpdate = Schemas["ReservationUpdate"];
export type ReservationStatus = ReservationOut["status"];
export type ContractOut = Schemas["ContractOut"];
export type ContractDetail = Schemas["ContractDetail"];
export type ContractCreate = Schemas["ContractCreate"];
export type ContractUpdate = Schemas["ContractUpdate"];
export type ContractStatus = ContractOut["status"];
export type PartyOut = Schemas["PartyOut"];
export type PartyIn = Schemas["PartyIn"];
export type ApprovalOut = Schemas["ApprovalOut"];
export type ApprovalBrief = Schemas["ApprovalBrief"];
export type ApprovalStatus = ApprovalOut["status"];
export type LeadSales = Schemas["LeadSales"];
export type OccupancyOut = Schemas["OccupancyOut"];
export type DocumentOut = Schemas["DocumentOut"];
export type DocumentKind = DocumentOut["kind"];

export const RESERVATION_STATUSES = [
  "active",
  "converted",
  "cancelled",
  "expired",
] as const satisfies readonly ReservationStatus[];
export const CONTRACT_STATUSES = [
  "draft",
  "pending_approval",
  "signed",
  "cancellation_pending",
  "cancelled",
] as const satisfies readonly ContractStatus[];
export const APPROVAL_STATUSES = [
  "pending",
  "approved",
  "rejected",
  "withdrawn",
] as const satisfies readonly ApprovalStatus[];
export const DOCUMENT_KINDS = [
  "contract_pdf",
  "receipt",
  "national_id",
  "agreement",
  "transfer",
  "cancellation",
  "handover",
  "other",
] as const satisfies readonly DocumentKind[];

// Payment plans, payments, charges, statements (Phase 6)
export type TemplateOut = Schemas["TemplateOut"];
export type TemplateCreate = Schemas["TemplateCreate"];
export type TemplateUpdate = Schemas["TemplateUpdate"];
export type TemplateItemIn = Schemas["TemplateItemIn"];
export type PlanType = TemplateOut["plan_type"];
export type Frequency = NonNullable<TemplateOut["frequency"]>;
export type PlanPreviewOut = Schemas["PlanPreviewOut"];
export type PlanSet = Schemas["PlanSet"];
export type LineIn = Schemas["LineIn"];
export type Statement = Schemas["Statement"];
export type InstallmentOut = Schemas["InstallmentOut"];
export type InstallmentKind = InstallmentOut["kind"];
export type InstallmentStatus = InstallmentOut["status"];
export type ChargeOut = Schemas["ChargeOut"];
export type ChargeStatus = ChargeOut["status"];
export type ChargeKind = ChargeOut["kind"];
export type PaymentOut = Schemas["PaymentOut"];
export type PaymentDetail = Schemas["PaymentDetail"];
export type PaymentCreate = Schemas["PaymentCreate"];
export type PaymentKind = PaymentOut["kind"];
/** How money moved (named apart from the lead's PaymentMethod preference). */
export type PaymentChannel = PaymentOut["method"];
export type ChequeStatus = NonNullable<PaymentOut["cheque_status"]>;
export type CollectionRow = Schemas["CollectionRow"];
export type CollectionsSummary = Schemas["CollectionsSummary"];
export type OverdueRunOut = Schemas["OverdueRunOut"];

export const PLAN_TYPES = ["cash", "installments", "custom"] as const satisfies readonly PlanType[];
export const FREQUENCIES = ["monthly", "quarterly", "semi_annual", "annual"] as const satisfies readonly Frequency[];
export const INSTALLMENT_KINDS = [
  "down_payment",
  "installment",
  "delivery",
  "maintenance",
  "other",
] as const satisfies readonly InstallmentKind[];
export const INSTALLMENT_STATUSES = [
  "pending",
  "partially_paid",
  "overdue",
  "paid",
  "waived",
  "cancelled",
] as const satisfies readonly InstallmentStatus[];
export const PAYMENT_KINDS = ["receipt", "refund", "reversal"] as const satisfies readonly PaymentKind[];
export const PAYMENT_CHANNELS = [
  "cash",
  "bank_transfer",
  "cheque",
  "card",
  "instapay",
] as const satisfies readonly PaymentChannel[];
export const CHEQUE_STATUSES = ["pending", "cleared", "bounced"] as const satisfies readonly ChequeStatus[];

// Brokers, commission rules, commissions, broker portal (Phase 7)
export type CompanyOut = Schemas["CompanyOut"];
export type CompanyDetail = Schemas["CompanyDetail"];
export type CompanyCreate = Schemas["CompanyCreate"];
export type CompanyUpdate = Schemas["CompanyUpdate"];
export type CompanyOption = Schemas["CompanyOption"];
export type BrokerStatus = CompanyOut["status"];
export type AgentOut = Schemas["AgentOut"];
export type AgentCreate = Schemas["AgentCreate"];
export type AgentUpdate = Schemas["AgentUpdate"];
export type RuleOut = Schemas["RuleOut"];
export type RuleCreate = Schemas["RuleCreate"];
export type RuleUpdate = Schemas["RuleUpdate"];
export type CommissionBasis = RuleOut["basis"];
export type CommissionOut = Schemas["CommissionOut"];
export type CommissionStatus = CommissionOut["status"];
export type CommissionTotals = Schemas["CommissionTotals"];
export type PortalMe = Schemas["PortalMe"];
export type PortalProject = Schemas["PortalProject"];
export type PortalUnit = Schemas["PortalUnit"];
export type PortalLead = Schemas["PortalLead"];
export type PortalLeadDetail = Schemas["PortalLeadDetail"];
export type PortalLeadCreate = Schemas["PortalLeadCreate"];
export type PortalLeadCreated = Schemas["PortalLeadCreated"];
export type PortalCommission = Schemas["PortalCommission"];

export const BROKER_STATUSES = ["active", "suspended"] as const satisfies readonly BrokerStatus[];
export const COMMISSION_BASES = ["net_price", "list_price"] as const satisfies readonly CommissionBasis[];
export const COMMISSION_STATUSES = [
  "pending",
  "eligible",
  "approved",
  "paid",
  "cancelled",
  "clawback_due",
  "clawed_back",
] as const satisfies readonly CommissionStatus[];

// Contract lifecycle: cancellation, transfer (tanazul), handover (Phase 8)
export type CancellationReasonOut = Schemas["CancellationReasonOut"];
export type CancellationReasonCreate = Schemas["CancellationReasonCreate"];
export type CancellationReasonUpdate = Schemas["CancellationReasonUpdate"];
export type CancellationQuote = Schemas["CancellationQuote"];
export type CancellationRequest = Schemas["CancellationRequest"];
export type CancellationApprove = Schemas["CancellationApprove"];
export type CancellationOut = Schemas["CancellationOut"];
export type CancellationDetail = Schemas["CancellationDetail"];
export type CancellationStatus = CancellationOut["status"];
export type CancellationRefundCreate = Schemas["CancellationRefundCreate"];
export type RefundOut = Schemas["RefundOut"];
export type TransferQuote = Schemas["TransferQuote"];
export type TransferRequest = Schemas["TransferRequest"];
export type TransferOut = Schemas["TransferOut"];
export type TransferParty = Schemas["TransferParty"];
export type TransferStatus = TransferOut["status"];
export type HandoverCreate = Schemas["HandoverCreate"];
export type ContractLifecycle = Schemas["ContractLifecycle"];
export type ApprovalKind = ApprovalOut["kind"];

export const CANCELLATION_STATUSES = [
  "pending_approval",
  "approved",
  "refunded",
  "rejected",
  "withdrawn",
] as const satisfies readonly CancellationStatus[];
export const TRANSFER_STATUSES = [
  "pending_approval",
  "completed",
  "rejected",
  "withdrawn",
] as const satisfies readonly TransferStatus[];
export const APPROVAL_KINDS = [
  "contract_discount",
  "contract_cancellation",
  "contract_transfer",
] as const satisfies readonly ApprovalKind[];

// Notifications (phase 9)
export type NotificationOut = Schemas["NotificationOut"];
export type NotificationSummary = Schemas["NotificationSummary"];
export type NotificationCategory = Schemas["Category"];
export type NotificationKind = Schemas["Kind"];
export type NotificationPreference = Schemas["PreferenceOut"];
export type NotificationPreferenceIn = Schemas["PreferenceIn"];
export type ReadAllOut = Schemas["ReadAllOut"];

export const NOTIFICATION_CATEGORIES = [
  "leads",
  "pipeline",
  "sales",
  "finance",
  "brokers",
  "lifecycle",
] as const satisfies readonly NotificationCategory[];

export type Role = UserOut["role"];
export type Locale = UserOut["locale"];

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

/** Display order, most to least senior. Broker is external and listed last. */
export const ROLES = [
  "admin",
  "sales_director",
  "sales_manager",
  "sales_agent",
  "finance",
  "viewer",
  "broker",
] as const satisfies readonly Role[];

/** Roles that can sit in the round-robin lead pool (mirrors SALES_ROLES on the backend). */
export const SALES_ROLES: ReadonlySet<Role> = new Set([
  "sales_agent",
  "sales_manager",
  "sales_director",
]);

export type Permission =
  | "users:read"
  | "users:manage"
  | "teams:read"
  | "teams:manage"
  | "audit:read"
  | "settings:read"
  | "settings:manage"
  | "projects:read"
  | "projects:manage"
  | "prices:manage"
  | "owner_share:manage"
  | "contacts:read"
  | "contacts:manage"
  | "contacts:merge"
  | "contacts:share_phone"
  | "leads:read"
  | "leads:manage"
  | "leads:assign"
  | "integrations:manage"
  | "activities:manage"
  | "holds:create"
  | "reservations:manage"
  | "contracts:read"
  | "contracts:manage"
  | "contracts:approve_discount"
  | "contracts:void"
  | "contracts:request_cancellation"
  | "contracts:approve_cancellation"
  | "contracts:request_transfer"
  | "contracts:approve_transfer"
  | "contracts:handover"
  | "plans:manage"
  | "payments:read"
  | "payments:record"
  | "payments:reverse"
  | "charges:waive"
  | "brokers:read"
  | "brokers:manage"
  | "commissions:manage"
  | "broker_portal:access"
  | "reports:read"
  | "reports:export"
  | (string & {});

// ---------------- reports (phase 10) ----------------
export type ReportOverview = Schemas["Overview"];
export type SalesReport = Schemas["SalesReport"];
export type InventoryReport = Schemas["InventoryReport"];
export type InventoryCounts = Schemas["InventoryCounts"];
export type CollectionsReport = Schemas["CollectionsReport"];
export type ReportName = "sales" | "inventory" | "collections";
