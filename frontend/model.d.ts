// The installed reader embeds a snapshot prepared by yanji.inspection.page.
// Numeric observations and rule operands here are *JSON text*, never JS numbers.
type Locale = "zh" | "en";
type Localized = Record<Locale, string>;
type Dictionary = Record<string, string>;
type Kind = "project" | "module" | "task" | "attempt" | "agent" | "delivery";
interface ComponentSpec {
  id: string;
  label: Localized;
  question: Localized;
  guide: Localized;
}
interface Finding extends Localized {
  code: string;
  scope?: string;
  transfer_id?: string;
  recipient_side?: "received" | "available";
  source?: string;
  side?: string;
  field?: string;
  fields?: string[];
  location?: string;
  original?: string;
  changes?: {field:string; sent?:string; received?:string}[];
  file?: string;
  file_id?: string;
}
interface FileRef {
  file: string;
  name: string;
  section: string;
  roles: Dictionary;
  origin?: string;
  attachments?: FileRef[];
  matched?: boolean;
  declaration?: {version_kind: string; version_sha256: string; author: string; statement: string; declared_by: string};
  role?: string;
  intent?: string;
  pointer?: string;
  field?: string;
  decision?: string;
  attempt_id?: string;
  channel?: string;
  side?: string;
  transfer_id?: string;
  check_id?: string;
  value_pointer?: string;
  values?: Dictionary;
}
interface Operand {
  literal?: string;
  path?: string;
  check_id?: string;
  reported?: string | null;
  adopted?: string | null;
  evidence?: string | null;
  observed?: string | null;
  binding?: string;
  validity?: boolean | null;
  validity_pointer?: string;
}
interface Rule {
  id: string;
  statement: string;
  left: Operand;
  right: Operand;
  operator: string;
  status?: string;
  pointer?: string;
}
interface Admission {
  rule_id: string;
  field: string;
  expected: string;
  observed?: string | null;
  status: string;
  pointer: string;
}
interface ToolIdentity {
  check_id: string;
  execution: string;
  configuration?: string;
  command_sha256?: string;
}
interface ToolCheck extends ToolIdentity {
  adapter: string;
  domain?: string | null;
  ledger_snapshots?: Record<string,string|null>;
  version?: string;
  version_kind: string;
  frozen?: string;
  archive?: string;
  process_status?: string;
  execution_complete?: boolean | null;
  reply?: string;
  evidence?: string;
  raw: {file: string; status: string}[];
  source_requirements?: {fact:string; file:string; pointer:string; compare:string; row_key?:string}[];
  raw_checks?: {fact:string; file:string; pointer:string|null; compare:string; status:string;
                host_pointer:string|null; source_length?:number}[];
  evidence_rules?: Admission[];
  provenance: Record<string,string|null>;
}
interface ToolUse extends ToolIdentity {
  node: string;
  task_id: string;
  run_id?: string;
  issues: unknown[];
  dependencies: {path: string; rule_id: string; binding?: string; status?: string}[];
}
interface Handoff {
  channel: string;
  transfer_id: string;
  check_id?: string;
  pinned: boolean;
  plan_sha256: string;
  recipient_side: "received" | "available";
  plan: string[];
  sent: string[];
  received: string[];
  available: string[];
  call_id?: string;
  case_id?: string;
  delivery_id?: string;
}
interface ScopeNode {
  id: string;
  kind: Kind;
  label: string;
  parent: string;
  records: FileRef[];
  notes: Finding[];
  findings: Finding[];
  rules: Rule[];
  checks: ToolCheck[];
  handoffs: Handoff[];
  event_order?: {node:string; sequence:number; file:string}[] | null;
  task_id?: string;
  run_id?: string;
  module?: string;
  attempt_id?: string;
  contract_sha256?: string;
  candidate_sha256?: string;
  reviewed_candidate_sha256?: string;
  status?: string;
  readback?: string;
  actual_sha256?: string | null;
  receipt_sha256?: string | null;
  actual_receipt_sha256?: string | null;
  tools_sha256?: string;
  source_verdict?: string;
  received_verdict?: string;
  execution_status?: string;
  goal?: string;
  scope?: string;
  object_id?: string;
  created_at?: string;
  action?: string;
  process_status?: string;
  published?: boolean;
  includes_diagnosis?: boolean;
  contract_version?: string;
  exclusions?: string[];
  coverage?: string;
}
interface Dossier {
  project: string;
  generated_at: string;
  selected_tasks: string[];
  components: ComponentSpec[];
  nodes: ScopeNode[];
  sections: (Localized & {id: string})[];
  files: Record<string, {path: string; sha256: string; source_mode?: string}>;
  routes: {channel: string; source: string; recipient: string}[];
  channels_selected: boolean;
  reverse: {versions: {kind: string; sha256: string; uses: ToolUse[]}[]; unresolved: {node: string}[]};
}
interface OriginalPreview {
  state: string;
  href: string;
  fields?: Dictionary;
  absent?: string[];
  long_fields?: string[];
  text?: string;
  arrays?: {path: string; size: number}[];
  more_arrays?: boolean;
}
interface Snapshot {
  review: Dossier;
  previews: Record<string, OriginalPreview>;
  snapshot_sha256?: string;
  review_sha256: string;
}
interface ReaderRoute {
  id: string;
  tab: string;
  version: string;
  check: string;
  runs: boolean;
  missing: boolean;
}
interface FieldFilter {
  folder: HTMLElement;
  summary: HTMLElement;
  registered: boolean;
  fields: string[];
}
type Action = () => void;
type TextPart = string | number | boolean | Node | null | undefined;
type Content = TextPart | TextPart[];
