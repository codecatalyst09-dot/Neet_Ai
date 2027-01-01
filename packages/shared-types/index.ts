/** Shapes of the JSON returned by apps/api. Keep in step with app/api/*.py and app/services/views.py. */

export type SubjectCode = "physics" | "chemistry" | "biology";
export type Letter = "A" | "B" | "C" | "D";
export type Difficulty = "easy" | "medium" | "hard";
export type TestKind = "full" | "subject" | "chapter" | "topic" | "pyq" | "custom" | "adaptive";
export type TestSource = "pyq" | "ai" | "mixed";
/** Which stored questions a test draws on: past papers, the coaching question bank, or both. */
export type Collection = "all" | "past" | "bank";
export type Origin = "pyq" | "bank" | "ai";
export type QuestionType = "conceptual" | "numerical" | "statements" | "match" | "assertion_reason" | "diagram";
export type QuestionStatus = "approved" | "pending" | "rejected";

export interface User {
  id: string;
  email: string;
  role: "student" | "admin";
  full_name: string;
  target_year: number | null;
  target_score: number | null;
  has_password: boolean;
  verified: boolean; // signs in through Neon Auth, which has checked the address
}

/** What works on this server. */
export interface SignInOptions {
  neon: boolean; // Neon Auth: mailed codes, password reset and Google
}

export interface Pattern {
  sections: { subject: SubjectCode; count: number }[];
  total_questions: number;
  duration_minutes: number;
  marks_correct: number;
  marks_wrong: number;
}

export interface SyllabusVersion {
  id: string;
  code: string;
  title: string;
  exam_year: number;
  issued_on: string | null;
  reference: string;
  pattern: Pattern;
  is_active: boolean;
}

export interface Syllabus {
  version: SyllabusVersion;
  versions: SyllabusVersion[];
  units: {
    id: number;
    subject: SubjectCode;
    number: number;
    title: string;
    official_text: string;
    page: number | null;
    chapters: { id: number; name: string; included: boolean; note: string }[];
  }[];
  left_out: { chapters: { name: string; subject: SubjectCode; reason: string }[]; subtopics: string[] };
}

export interface Chapter {
  id: number;
  name: string;
  slug: string;
  subject: SubjectCode;
  section: string;
  class_level: number;
  included: boolean;
  pyq_count: number;
  bank_count: number;
  ai_count: number;
}

/** One chapter of the coaching question bank, with where the syllabus and the books cover it. */
export interface BankChapter {
  id: number;
  name: string;
  subject: SubjectCode;
  unit: { number: number; title: string } | null;
  books: string[];
  sheets: string[];
  questions: number;
  usable: number;
  repeats: number;
  outside: number;
  unverified: number;
}

export interface Topic {
  id: number;
  name: string;
  included: boolean;
  note: string;
  question_count: number;
  /** how many of them are from the question bank */
  bank_count: number;
}

export interface Paper {
  exam: "NEET" | "AIPMT";
  year: number;
  paper_code: string;
  questions: number;
  eligible: number;
}

/** What recent papers look like. Shares are fractions of 1. */
export interface PaperPattern {
  years: number[];
  papers: number;
  span: number[];
  sections: {
    subject: SubjectCode;
    count: number;
    types: Partial<Record<QuestionType, number>>;
    types_before_2019: Partial<Record<QuestionType, number>>;
    levels: Partial<Record<Difficulty, number>>;
    chapters: { id: number; name: string; expected: number; bank: number; per_paper: (number | null)[] }[];
  }[];
}

export interface TestConfig {
  kind: TestKind;
  source?: TestSource;
  collection?: Collection;
  paper?: Pick<Paper, "exam" | "year" | "paper_code">;
  subjects?: SubjectCode[];
  chapter_ids?: number[];
  topic_ids?: number[];
  count?: number;
  duration_minutes?: number;
  difficulty_mix?: Record<Difficulty, number>;
  ai_share?: number;
  fill_with_pyq?: boolean;
  title?: string;
}

export interface AttemptSummary {
  id: string;
  status: "in_progress" | "submitted" | "auto_submitted";
  started_at: string;
  deadline_at: string;
  submitted_at: string | null;
  score: number | null;
  max_score: number | null;
  accuracy: number | null;
}

export interface MockTest {
  id: string;
  title: string;
  kind: TestKind;
  source: TestSource;
  status: "generating" | "ready" | "failed";
  progress: number;
  stage: string;
  error: string | null;
  total_questions: number;
  duration_minutes: number;
  marks_correct: number;
  marks_wrong: number;
  max_score: number;
  composition: {
    pyq?: number;
    bank?: number;
    ai?: number;
    ai_shortfall_filled_with_pyq?: number;
    by_subject?: Partial<Record<SubjectCode, number>>;
    by_type?: Partial<Record<QuestionType, number>>;
  };
  config: TestConfig;
  created_at: string;
  attempts: AttemptSummary[];
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  size: number;
}

export interface QuestionView {
  id: string;
  stem: string;
  options: { label: Letter; text: string; figures: string[] }[];
  figures: string[];
  type: string;
  origin: Origin;
  chapter: string;
  /** Null during a test when the topic's name would point at an option. */
  topic: string | null;
  /** Where the NCERT books teach it, or the official syllabus unit when they do not. */
  reference: { kind: "book" | "syllabus"; label: string; heading: string | null } | null;
}

export interface ExamQuestion extends QuestionView {
  position: number;
  section: SubjectCode;
}

export interface SavedResponse {
  selected: Letter | null;
  marked_for_review: boolean;
  low_confidence: boolean;
  time_spent_seconds: number;
}

export interface Attempt {
  id: string;
  test_id: string;
  title: string;
  status: AttemptSummary["status"];
  started_at: string;
  deadline_at: string;
  server_time: string;
  duration_minutes: number;
  marks_correct: number;
  marks_wrong: number;
  questions: ExamQuestion[];
  responses: Record<string, SavedResponse>;
  warnings: number;
  max_warnings: number;
}

export interface Bucket {
  total: number;
  correct: number;
  incorrect: number;
  unanswered: number;
  score: number;
  seconds: number;
  accuracy: number | null;
  avg_seconds: number | null;
  name?: string;
  subject?: SubjectCode;
  chapter?: string;
}

export type PaceKey = "under_30s" | "30_to_60s" | "60_to_120s" | "over_120s";

export interface AttemptResult {
  attempt_id: string;
  test_id: string;
  title: string;
  kind: TestKind;
  status: AttemptSummary["status"];
  score: number;
  max_score: number;
  percent: number | null;
  correct: number;
  incorrect: number;
  unanswered: number;
  accuracy: number | null;
  time_taken_seconds: number;
  duration_minutes: number;
  submitted_at: string;
  marks_correct: number;
  marks_wrong: number;
  stopped_by_warnings: boolean;
  breakdown: Record<"subject" | "section" | "chapter" | "topic" | "difficulty" | "type", Record<string, Bucket>> & {
    pace: Record<PaceKey, { count: number; correct: number }>;
  };
}

export interface Citation {
  n?: number;
  used?: boolean;
  kind: string;
  id: string;
  ref: string;
  label: string;
  document: string | null;
  publisher: string | null;
  page: number | null;
  url: string | null;
  chapter: string;
  origin: Origin | null;
}

export interface ReviewQuestion extends QuestionView {
  public_id: string;
  correct_answers: Letter[];
  scoring: "normal" | "multiple" | "dropped";
  answer_source: string;
  solution: string | null;
  solution_source: string | null;
  difficulty: Difficulty;
  difficulty_source: string;
  chapter_id: number;
  chapter: string;
  topic: string | null;
  subject: SubjectCode;
  source: Citation;
  verified: boolean;
  quality: { checks?: Record<string, string | number>; scorecard?: Record<string, unknown>; human_review?: string } | null;
}

export interface AnalysedQuestion extends ReviewQuestion {
  position: number;
  section: SubjectCode;
  selected: Letter | null;
  is_correct: boolean | null;
  marks: number;
  time_spent_seconds: number;
  answer_changes: number;
  /** every choice in order, "-" for a cleared answer; empty when it was not recorded */
  answer_path?: string;
  marked_for_review: boolean;
  low_confidence: boolean;
  report?: MyReport | null;
}

export type ReportKind = "answer" | "text" | "figure" | "place" | "syllabus" | "other";
export type ReportStatus = "open" | "fixed" | "dismissed";

/** The student's own newest report on a question. */
export interface MyReport {
  kind: ReportKind;
  note: string;
  status: ReportStatus;
  reply: string;
  created_at: string;
}

export interface Mistake {
  reason: "wrong" | "guessed";
  /** 0 to 3: the next gap is 1, 3, 7 or 21 days */
  step: number;
  missed: number;
  due_at: string;
  learned_at: string | null;
  added_at: string;
  ready: boolean;
}

export interface NotebookSummary {
  due: number;
  waiting: number;
  learned: number;
  next_due_at: string | null;
}

export interface NotebookCard extends QuestionView {
  subject: SubjectCode;
  mistake: Mistake;
}

/** One answered notebook question: now with its key. */
export interface NotebookResult extends ReviewQuestion {
  selected: Letter | null;
  is_correct: boolean;
  low_confidence: boolean;
  time_spent_seconds: number;
  mistake: Mistake;
  report: MyReport | null;
}

export interface StudyChapter {
  chapter_id: number;
  chapter: string;
  subject: SubjectCode;
  /** marks this chapter is likely to cost in one full paper */
  marks_per_paper: number;
  marks_lost: number;
  questions: number;
  wrong: number;
  skipped: number;
  expected_questions: number;
  read: {
    kind: "book" | "syllabus";
    book: string;
    chapter: number;
    title: string;
    section: string;
    heading: string | null;
    first_page: number | null;
    last_page: number | null;
    marks: number;
  }[];
  config: TestConfig;
}

/** Lists hold question ids. */
export interface AttemptTiming {
  pace_seconds: number;
  slow_over: number;
  rushed_under: number;
  slow: string[];
  slow_seconds: number;
  slow_right: number;
  rushed: string[];
  rushed_marks: number;
  changed_to_wrong: string[];
  changed_to_wrong_marks: number;
  changed_to_right: string[];
  changed_to_right_marks: number;
  unopened: number;
  changes_not_recorded: number;
}

export interface TimeAnalysis {
  subjects: ({ subject: SubjectCode } & Record<
    | "answered" | "slow" | "slow_right" | "slow_seconds" | "rushed" | "rushed_marks"
    | "changed_to_wrong" | "changed_to_wrong_marks" | "changed_to_right" | "changed_to_right_marks",
    number
  >)[];
  slow_chapters: { chapter_id: number; chapter: string; subject: SubjectCode; questions: number; seconds: number }[];
  changes_not_recorded: number;
}

export interface Recommendation {
  title: string;
  reason: string;
  config: TestConfig;
}

export interface Analysis {
  result: AttemptResult;
  questions: AnalysedQuestion[];
  timing?: AttemptTiming;
  recommendations: Recommendation[];
  /** what the student thought of the test; null until they say */
  feedback?: TestFeedback | null;
}

export type Hardness = "easy" | "right" | "hard";

export interface TestFeedback {
  /** 1 (poor) to 5 (great) */
  rating: number;
  difficulty: Hardness | null;
  note: string;
  created_at: string;
}

export interface FeedbackList extends Page<TestFeedback & { id: string; test: string; kind: string; score: number; max_score: number }> {
  summary: { count: number; finished: number; average: number | null; ratings: Record<string, number>; difficulty: Record<Hardness, number> };
}

export interface ChapterStat {
  chapter_id: number;
  chapter: string;
  subject: SubjectCode;
  seen: number;
  attempted: number;
  correct: number;
  accuracy: number | null;
  avg_seconds: number | null;
  low_confidence: number;
  repeated_mistakes: number;
  weakness: number;
  enough_data: boolean;
}

export interface Dashboard {
  tests_attempted: number;
  average_percent: number | null;
  best_percent: number | null;
  best_full_mock_score: number | null;
  accuracy: number | null;
  questions_answered: number;
  average_seconds_per_question: number | null;
  subjects: { subject: SubjectCode; accuracy: number | null; answered: number; percent: number | null; avg_seconds: number | null }[];
  difficulty: { level: Difficulty; accuracy: number | null; answered: number }[];
  pace: { bucket: PaceKey; answered: number; accuracy: number | null }[];
  trend: {
    attempt_id: string;
    title: string;
    date: string;
    percent: number;
    score: number;
    max_score: number;
    accuracy: number | null;
    kind: TestKind;
  }[];
  weak_chapters: ChapterStat[];
  chapters: ChapterStat[];
  progress: { chapters_practised: number; chapters_total: number };
  recommendations: Recommendation[];
}

export interface ChatAction {
  type: string;
  label: string;
  href: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
  actions: ChatAction[];
}

export interface ChatReply {
  thread_id: string;
  id: string;
  reply: string;
  citations: Citation[];
  actions: ChatAction[];
  model_available: boolean;
}

export interface Explanation {
  question_id: string;
  correct_answers: Letter[];
  explanation: string | null;
  source: string | null;
  agrees_with_key: boolean;
  model_answer?: Letter;
  citations: Citation[];
}

// ---------------------------------------------------------------- admin

export type DocumentKind = "question_paper" | "answer_key" | "syllabus" | "ncert" | "official_notice" | "question_bank" | "formula_sheet";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface AdminDocument {
  id: string;
  kind: DocumentKind;
  filename: string;
  title: string;
  publisher: string;
  is_official: boolean;
  rights_note: string;
  exam: string | null;
  year: number | null;
  paper_code: string | null;
  pages: number;
  size_bytes: number;
  created_at: string;
  questions: number;
}

export interface IngestionJob {
  id: string;
  document_id: string;
  filename: string;
  kind: DocumentKind;
  status: JobStatus;
  stage: string;
  progress: number;
  attempts: number;
  max_attempts: number;
  stats: Record<string, number>;
  warnings: string[];
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface AdminQuestion extends ReviewQuestion {
  /** The page could not be read reliably, and nobody has compared the text with it yet. */
  show_original: boolean;
  original_url: string | null;
  status: QuestionStatus;
  exam: string;
  year: number | null;
  paper_code: string | null;
  number: number | null;
  topic_id: number | null;
  parse_issues: string[];
  duplicate_of: string | null;
  updated_at: string;
  eligible: boolean | null;
  eligibility_reason: string;
  regraded_attempts?: number;
}

export interface Overview {
  questions: Record<
    "total" | "approved" | "pending" | "rejected" | "pyq" | "ai" | "duplicates" | "unverified" | "text_unchecked" | "eligible",
    number
  >;
  by_subject: { subject: SubjectCode; difficulty: Difficulty; count: number }[];
  documents: Partial<Record<DocumentKind, number>>;
  ncert_passages: number;
  formula_passages: number;
  jobs: Partial<Record<JobStatus, number>>;
  users: number;
  tests_finished: number;
  /** questions with an open report */
  reported?: number;
  syllabus: string | null;
  model_available: boolean;
}

/** what the server can do; Vercel cannot run imports or the accuracy check */
export interface AdminFeatures {
  long_jobs: boolean;
}

export interface PublicStats {
  total: number; // every question read from the papers and banks, repeats included
  questions: number; // different questions a test can use: verified and inside the active syllabus
  from_papers: number;
  from_banks: number;
  with_book: number; // of those, how many name their NCERT section
  formula_sheets: number;
  papers: number;
  first_year: number | null;
  last_year: number | null;
  chapters: number;
  syllabus: string | null;
}

export interface ReportedQuestion {
  question: AdminQuestion;
  reports: { id: string; kind: ReportKind; note: string; created_at: string; reply: string; closed_at: string | null }[];
}

export interface BookSection {
  id: string;
  label: string;
  heading: string;
  topics: string[];
}

/** One unit that differs from the previous official text. */
export interface SyllabusChange {
  id: number;
  status: "changed" | "new" | "gone";
  subject: SubjectCode;
  number: number;
  title: string;
  removed: string[];
  added: string[];
  topics: { entry_id: number; name: string; left_out: boolean }[];
  rules: { id: number; label: string }[];
  back: (
    | { type: "rule" | "topic" | "chapter"; id: number; label: string }
    | { type: "named"; label: string; questions: string[]; allowed: boolean }
  )[];
  checked: boolean;
}

export interface SyllabusEffect {
  compared_with: string | null;
  leaving: EffectSide;
  coming: EffectSide;
}
export interface EffectSide {
  total: number;
  groups: { reason: string; count: number; examples: { public_id: string; chapter: string; stem: string }[] }[];
}

export interface SyllabusRules {
  review?: SyllabusChange[];
  eligible: number;
  ineligible: number;
  exclusions: { id: number; label: string; chapter_ids: number[]; is_enabled: boolean }[];
  entries: {
    id: number;
    chapter_id: number;
    chapter: string;
    subject: SubjectCode;
    topic_id: number | null;
    topic: string | null;
    included: boolean;
    note: string;
  }[];
}

export interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  role: User["role"];
  is_active: boolean;
  verified: boolean;
  email_verified_at: string | null;
  sign_in_method: "password" | "email" | "google" | null; // the last way they signed in
  last_login_at: string | null;
  tests_finished: number;
}

export interface ModelSettings {
  base_url: string;
  model: string;
  solver_model: string;
  api_key_set: boolean;
  available: boolean;
  embedding_model: string;
  reranker_model: string;
  check: {
    status: "never" | "running" | "done" | "failed";
    passed: boolean;
    required: number;
    model?: string;
    correct?: number;
    total?: number;
    accuracy?: number;
    error?: string;
    at?: string;
  };
}

export interface AiStatus {
  model_available: boolean;
  /** the model has passed its accuracy check, so its explanations are saved for everyone */
  trusted: boolean;
}

export interface AiLog {
  id: string;
  kind: string;
  model: string;
  status: "running" | "succeeded" | "failed" | "disagreed";
  request: Record<string, unknown>;
  trace: unknown;
  tokens_in: number;
  tokens_out: number;
  duration_ms: number;
  error: string | null;
  created_at: string;
}

export interface AuditEntry {
  id: string;
  actor: string | null;
  action: string;
  entity: string;
  entity_id: string;
  changes: Record<string, unknown>;
  created_at: string;
}

export interface Usage {
  attempts_per_day: { date: string; attempts: number; average_percent: number | null }[];
  ai_usage: { kind: string; status: string; runs: number; tokens_in: number; tokens_out: number }[];
  observed_difficulty: number;
}
