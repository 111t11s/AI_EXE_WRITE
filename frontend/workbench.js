import {authenticatedFetch, getAuthToken, resolveApiBaseUrl, setAuthToken} from './api-client.js';
import {createGenerationView, postGeneration, watchGeneration} from './generation-stream.js';

const API_BASE_URL = resolveApiBaseUrl(window.AITXT_CONFIG?.apiBaseUrl);
const $ = (id) => document.getElementById(id);
const statusNames = {planning: '规划中', writing: '写作中', completed: '已完成', paused: '暂停',
  planned: '待写作', draft: '草稿', reviewed: '已审读', published: '已发布',
  approved: '已确认', active: '使用中', archived: '已归档'};
const labels = {genre: '小说类型', setting: '时代与背景', power_system: '力量体系', cheat: '金手指',
  protagonist: '主角设定', goal: '主角目标', tone: '故事基调', length: '篇幅规划'};
const factionAlignments = ['绝对正义', '结果正义', '中立', '利己之恶', '绝对邪恶'];
const factionBehaviors = ['守序', '务实', '混乱'];
const factionChoiceOptions = values => [{value: '', label: '未标注'},
  ...values.map(value => ({value, label: value}))];
const characterRolePositions = ['主角', '核心角色', '配角', '背景群像'];
const characterRoleFunctions = ['男主', '女主', '红颜·道侣', '反派·对手', '导师·引路人', '亲人·羁绊',
  '盟友·战友', '组织·阵营核心', '特殊存在', '其他'];
const thinkingStorageKey = 'aitxt.thinking';
// 深度思考开关默认开启；关闭后生成请求会带 thinking=false，请模型不要输出思考过程。
const savedThinking = () => { try { return localStorage.getItem(thinkingStorageKey) !== 'off'; } catch { return true; } };
// AI 消痕页默认只看「超过 3 条痕迹」的章节；阈值记在本机，下次进来沿用。
const savedHumanizeThreshold = () => {
  try {
    const value = Number(localStorage.getItem('aitxt.humanizeThreshold'));
    return Number.isFinite(value) && value >= 0 ? value : 3;
  } catch { return 3; }
};
const pageSize = 15;
// 正文创作的章节栏每页条数；比通用列表更小，便于配合“第 N / M 页”跳转。
const chapterPageSize = 3;
// 任务中心默认按「当天」筛选；用本地日期算 UTC 区间，后端按创建时间过滤。
function localDateString(date) {
  const pad = value => String(value).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

const taskDateChoices = [['today', '今天'], ['yesterday', '昨天'], ['7d', '近 7 天'], ['30d', '近 30 天'], ['all', '全部日期']];
const taskStatusChoices = [['running', '生成中'], ['completed', '已完成'], ['failed', '未完成']];

function taskDateWindow() {
  const preset = state.taskDatePreset;
  if (preset === 'all') return {};
  const now = new Date();
  const dayMs = 24 * 3600 * 1000;
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const tomorrow = new Date(todayStart.getTime() + dayMs);
  if (preset === 'yesterday') return {since: new Date(todayStart.getTime() - dayMs).toISOString(),
    until: todayStart.toISOString()};
  if (preset === '7d' || preset === '30d') {
    const days = preset === '7d' ? 7 : 30;
    return {since: new Date(todayStart.getTime() - (days - 1) * dayMs).toISOString(), until: tomorrow.toISOString()};
  }
  if (preset === 'custom') {
    const [year, month, day] = (state.taskDate || localDateString(now)).split('-').map(Number);
    const start = new Date(year, (month || 1) - 1, day || 1);
    return {since: start.toISOString(), until: new Date(start.getTime() + dayMs).toISOString()};
  }
  return {since: todayStart.toISOString(), until: tomorrow.toISOString()};
}
const initialState = () => ({projects: [], project: null, libraryOwner: 'all', worlds: [], outlines: [], tab: 'overview',
  outline: null, volumes: null, volume: null, volumeChapters: null, beats: null, page: null, chapter: null, chapterId: null,
  overviewPage: 1, chapterReadPage: 1,
  characters: null, characterProfiles: null, characterProgress: null, factions: null, characterRelationships: null,
  characterError: null, characterLoading: false, characterOutlineId: null, characterPage: 1,
  consistencyPage: null, consistencyLoading: false, consistencyError: null, consistencySelection: new Map(),
  volumeIndex: null, consistencyReport: null,
  entityReviews: null, entityReviewsLoading: false, entityCharacters: [], entityFactions: [],
  approvals: null, approvalsLoading: false, approvalsBusy: false,
  approvalSelection: new Set(),
  projectStats: null,
  creationPlan: null, creationPlanLoading: false, creationPlanError: null,
  creationSeedDraft: null, creationSeedStep: 0, creationSeedOptions: [],
  creationSeedDirection: '', creationSeedOptionLoading: false,
  creationSeedEditing: false, creationSeedSaving: false, creationSeedSaveTimer: null,
  creationSeedCandidates: [], creationSeedCandidateLoading: false,
  creationMode: 'seed', creationContinuation: null, creationContinuationOptions: [],
  creationContinuationLoading: false, creationContinuationSelected: -1,
  workshopWorldTemplates: [], workshopCharacterTemplates: [], workshopPlotTemplates: [],
  workshopWorldSelection: new Set(), workshopCharacterSelection: new Set(), workshopPlotSelection: new Set(),
  workshopTemplateSaving: false,
  creationFactions: [], creationCharacters: [],
  creationWorkPanel: 'seed',
  creationWorkTemplateTab: 'world',
  creationWorkTemplatePage: 1,
  creationWorkEntityPage: {faction: 1, character: 1},
  creationWorkProjectId: null,
  foreshadowPage: null, foreshadowStatus: 'all', foreshadowCategory: 'all', foreshadowLevel: 'all', foreshadowLoading: false,
  foreshadowPane: 'foreshadows', factsPage: 1, facts: [], factsError: '',
  miscPage: null, miscType: 'all', miscScope: 'all', miscLoading: false, miscVolumes: [],
  consistencyIssuePage: 1, consistencySelectedIssues: new Set(), consistencyShowReport: false, consistencyReportKey: null,
  trash: null, trashLoading: false, trashError: null, trashPage: 1, trashSelection: new Set(),
  trends: null, trendsLoading: false, trendsError: null, trendsSelection: new Map(), trendsSelectedSources: null,
  trendsQuery: '', trendsSearched: null, trendsSearchedSelection: new Map(), documentFiles: [], documentText: '',
  fileSection: 'compose', documentHistory: null, documentReport: null,
  settingHistory: null, settingReport: null, settingLoading: false,
  expansionNote: '保留已有核心概念和力量来源，只补充细节，不要重新拆题。',
  trendSearchLoading: false, trendsGenre: '都市、玄幻、言情、悬疑等网文类型', trendsAudience: '关注热门网络小说的读者',
  trendsNote: '根据上传文本提炼可写题材；不得照搬原文、原有人物或情节。',
  taskCategoryFilter: new Set(), taskProjectId: 'all', taskStatusFilter: new Set(), taskPage: 1, taskPageSize: 5,
  taskDatePreset: 'today', taskDate: localDateString(new Date()), openTaskFilter: null,
  tasksLoaded: false, tasksError: null, taskSelection: new Set(),
  taskMeta: null, completedTotal: 0,
  healthReport: null, healthLoading: false, healthSelected: new Set(), healthIgnored: new Set(), healthPage: 1,
  bookConsistency: null, bookConsistencyLoading: false, bookConsistencyError: null, bookConsistencyIssuePage: 1,
  healthFilter: {level: 'all', kind: 'all', q: '', from: '', to: '', unhandled: true},
  humanizeRows: null, humanizeLoading: false, humanizeSelected: new Set(), humanizeStrength: 'standard',
  humanizeThreshold: savedHumanizeThreshold(), humanizeOnlyAbove: true, humanizePage: 1,
  readerReport: null, readerCheckedAt: null, readerLoading: false, readerError: null,
  readerPage: 1, readerSubmitting: false, readerJobId: null,
  lastTask: null,
  preferences: null, healthSnapshots: [], healthDiff: null,
  modelOptions: [], modelChoice: '', modelSystemDefault: '',
  busy: false, screen: 'project', reviews: new Map()});
const state = initialState();
let account = null;
let routeReady = false;
let routeSuppressPush = false;
const sequence = {};
const view = $('view');

function element(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === 'click') node.addEventListener('click', value);
    else if (key === 'change') node.addEventListener('change', value);
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  node.append(...children.flat().filter((item) => item != null));
  return node;
}

const button = (text, click, style = 'secondary', disabled = false) =>
  element('button', {type: 'button', class: `button ${style}`, click, disabled}, text);
const readOnlyProject = () => Boolean(account?.is_admin && state.project && state.project.account_id !== account.id);
const importedBook = () => Boolean(state.project?.imported_from);
// 导入的作品只开放阅读：所有写操作按钮统一隐藏。
const mutationButton = (...args) => readOnlyProject() || importedBook() ? null : button(...args);
const projectOwner = project => project.owner_username ?
  `${project.owner_display_name || project.owner_username}（${project.owner_username}）` :
  project.account_id ? `账号 #${project.account_id}` : '未分配账号';
const pill = (text, warm = false) => element('span', {class: `pill${warm ? ' warm' : ''}`}, text);
const prose = (text) => element('p', {class: 'prose'}, text || '暂无内容');
const muted = (text) => element('p', {class: 'muted'}, text);
const rule = () => element('hr', {class: 'rule'});
const actions = (...items) => element('div', {class: 'actions'}, ...items);
const stack = (...items) => element('div', {class: 'stack'}, ...items);

function factionStructureTree(structure) {
  const text = String(structure || '').trim();
  if (!text) return null;
  return element('div', {class: 'faction-structure-block'},
    element('h4', {}, '组织架构'),
    element('pre', {class: 'faction-structure-tree'}, text));
}
const key = (name) => (sequence[name] = (sequence[name] ?? 0) + 1);
const current = (name, token) => sequence[name] === token;

// 这些前缀的接口都是生成类任务，支持「深度思考」开关（thinking 字段）。
const generationPathPrefixes = ['/writing/', '/trends/', '/document-topics/', '/creation-plans/'];
const isGenerationPath = path => generationPathPrefixes.some(prefix => path.startsWith(prefix));

async function api(path, {method = 'GET', data, filters} = {}) {
  const requestingToken = getAuthToken();
  const query = new URLSearchParams(filters ?? {}).toString();
  const response = await authenticatedFetch(`${API_BASE_URL}${path}${query ? `?${query}` : ''}`, {
    method, cache: 'no-store',
    ...(data !== undefined ? (data instanceof FormData ? {body: data} : {
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(data),
    }) : {}),
  });
  const body = await response.json().catch(() => null);
  if (getAuthToken() !== requestingToken) {
    const error = new Error('登录状态已变更，请重新操作。');
    error.status = 401;
    throw error;
  }
  if (!response.ok) {
    const detail = body?.detail;
    const message = Array.isArray(detail) ? detail.map((item) => item.msg).join('；') : detail;
    const error = new Error(typeof message === 'string' ? message : `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return body;
}

const post = (path, data = {}) => api(path, {method: 'POST', data});

let progressChapterCache = {projectId: null, map: new Map()};
let progressChapterLoading = false;

function chapterLabelForId(id) {
  const item = progressChapterCache.map.get(Number(id));
  if (!item) return '';
  return `第 ${item.chapter_number} 章${item.title ? `《${item.title}》` : ''}`;
}

function humanizeChapterIds(text) {
  if (!text || !progressChapterCache.map.size) return text;
  return String(text).replace(/(["']?chapter_id["']?\s*[:=]\s*)(\d+)/g, (match, prefix, id) => {
    const label = chapterLabelForId(id);
    return label ? `${prefix}${id}（${label}）` : match;
  });
}

async function ensureProgressChapterMap(projectId) {
  if (!projectId || progressChapterCache.projectId === projectId || progressChapterLoading) return;
  progressChapterLoading = true;
  try {
    const map = new Map();
    let offset = 0;
    for (let page = 0; page < 10; page += 1) {
      const data = await api('/chapters', {filters: {project_id: projectId, limit: 100, offset}});
      const items = data.items || [];
      items.forEach(item => map.set(Number(item.id), item));
      offset += items.length;
      if (!items.length || offset >= (data.total || 0)) break;
    }
    progressChapterCache = {projectId, map};
  } catch (error) {
    progressChapterCache = {projectId, map: new Map()};
  } finally {
    progressChapterLoading = false;
  }
}

const progressGeneration = createGenerationView($('task-progress-stream'), {transformThinking: humanizeChapterIds});
$('toggle-thinking')?.addEventListener('click', () => {
  const details = document.querySelector('#task-progress-stream .generation-thinking');
  if (!details || details.hidden) {
    notify('本次没有收到模型思考内容。');
    return;
  }
  details.open = !details.open;
  $('toggle-thinking').textContent = details.open ? '收起' : '展开';
});
$('task-flow-toggle')?.addEventListener('click', () => {
  const detail = $('task-flow-detail');
  if (!detail) return;
  detail.hidden = !detail.hidden;
  $('task-flow-toggle').textContent = detail.hidden ? '展开' : '收起';
  $('task-flow-toggle').setAttribute('aria-expanded', String(!detail.hidden));
});
$('task-flow-result')?.addEventListener('click', () => {
  openTaskResultDialog();
});
const jobStatuses = {running: '生成中', completed: '已完成', failed: '未完成'};
const taskCategories = [['all', '全部任务'], ['worldbuilding', '世界观'], ['outline', '大纲'], ['characters', '角色'],
  ['templates', '模板'], ['draft', '正文'], ['plan', '章节规划'], ['review', '审读'], ['topics', '选题'], ['setting', '设定'], ['other', '其他']];
const templateTaskKinds = ['character_template', 'character_template_batch', 'character_template_extend',
  'plot_template', 'plot_template_batch', 'faction_template', 'faction_template_batch',
  'world_template_analyze', 'world_template_batch'];
const taskKindCategory = kind => kind === 'character_progress' ? 'characters' :
  kind === 'batch_draft' ? 'draft' : ['consistency_repair', 'consistency_stage', 'chapter_conformance'].includes(kind) ? 'other' :
    kind === 'trends' ? 'topics' : kind === 'world_template' ? 'worldbuilding'
      : ['outline_directions', 'outline_adopt', 'outline_skeleton', 'outline_requirements', 'outline_brief'].includes(kind) ? 'outline'
      : kind === 'plan_chapter' ? 'plan' : ['draft_chapter', 'humanize', 'humanize_batch', 'health_fix'].includes(kind) ? 'draft'
      : templateTaskKinds.includes(kind) ? 'templates' : kind;
const taskCategoryName = kind => taskCategories.find(([value]) => value === taskKindCategory(kind))?.[1] || '其他';
const taskProjectName = projectId => {
  if (projectId === 'all') return '全部书籍';
  if (projectId === 'unassigned') return '新小说';
  return state.projects.find(project => String(project.id) === String(projectId))?.title || '小说任务';
};
const taskProjectOptions = () => {
  const rows = state.taskMeta?.projects || [];
  const ids = new Set(rows.map(row => row.project_id == null ? 'unassigned' : String(row.project_id)));
  return [['all', '全部书籍'],
    ...state.projects.filter(project => ids.has(String(project.id)))
      .map(project => [String(project.id), project.title || '未命名小说']),
    ...(ids.has('unassigned') ? [['unassigned', '新小说']] : [])];
};
let jobList = [];
let outlinePlanDraft = null;
let jobsTimer = null;
let jobsLoading = false;
let progressId = null;
let progressAbort = null;
let consistencyProgress = null;
let noticeTimer = null;
let taskChildrenTimer = null;
let taskChildrenPage = 1;
const TASK_CHILDREN_PAGE_SIZE = 8;
// 批量父任务只编排子任务，不产生模型思考/正文；进度页直接展示子任务列表。
const BATCH_STREAM_HIDDEN_KINDS = ['character_template_batch', 'plot_template_batch', 'faction_template_batch',
  'world_template_batch'];
// 最近一次修复请求：失败后可以按当前正文原样重提（allow_stale）。
let lastRepairRequest = null;
let childTaskTimer = null;
let childTaskId = null;
let childTaskToken = null;

const taskChildDialog = $('task-child-dialog');
const closeTaskChild = () => {
  if (childTaskTimer) clearInterval(childTaskTimer);
  childTaskTimer = null;
  childTaskId = null;
  childTaskToken = null;
  if (taskChildDialog.open) taskChildDialog.close();
};
$('close-task-child').onclick = closeTaskChild;
$('close-task-child-foot').onclick = closeTaskChild;
taskChildDialog.addEventListener('cancel', closeTaskChild);

const taskResultDialog = $('task-result-dialog');
const closeTaskResult = () => { if (taskResultDialog?.open) taskResultDialog.close(); };
const closeTaskResultButton = $('close-task-result');
if (closeTaskResultButton) closeTaskResultButton.onclick = closeTaskResult;
const closeTaskResultFoot = $('close-task-result-foot');
if (closeTaskResultFoot) closeTaskResultFoot.onclick = closeTaskResult;

function openTaskResultDialog() {
  if (!taskResultDialog) return;
  const box = $('task-progress-result');
  if (box && !box.childElementCount) box.replaceChildren(muted('任务完成后可在这里查看最终结果。'));
  if (!taskResultDialog.open) taskResultDialog.showModal();
}

function stopTaskChildren() {
  if (taskChildrenTimer) clearInterval(taskChildrenTimer);
  taskChildrenTimer = null;
  if (childTaskTimer) clearInterval(childTaskTimer);
  childTaskTimer = null;
  childTaskId = null;
  childTaskToken = null;
  if ($('task-child-dialog').open) $('task-child-dialog').close();
}

function stopProgress() {
  progressAbort?.abort();
  progressAbort = null;
  progressId = null;
  consistencyProgress = null;
  document.body.classList.remove('task-progress-open');
  stopTaskChildren();
  closeTaskResult();
}

function jobProgressBar(job) {
  const barClass = job.status === 'completed' ? 'completed' : job.status === 'failed' ? 'failed' : 'running';
  return element('div', {class: `task-row-progress ${barClass}`, role: 'progressbar',
    'aria-valuemin': '0', 'aria-valuemax': '100',
    'aria-valuenow': job.status === 'completed' ? '100' : job.status === 'failed' ? '100' : '45'},
    element('span'));
}

function jobRow(job) {
  const project = state.projects.find(item => item.id === job.project_id);
  const projectName = project?.title || (job.kind === 'worldbuilding' ? '新小说' : '小说任务');
  const terminal = ['completed', 'failed'].includes(job.status);
  const checkbox = element('input', {type: 'checkbox', class: 'task-select', checked: state.taskSelection.has(job.id),
    disabled: !terminal, 'aria-label': `选择任务：${job.title}`, change: event => {
      if (event.target.checked) state.taskSelection.add(job.id);
      else state.taskSelection.delete(job.id);
      render();
    }});
  return element('div', {class: 'task-row', 'data-job-id': job.id},
    element('label', {class: 'task-select-box', title: terminal ? `选择任务：${job.title}` : '生成中的任务完成后才能删除'}, checkbox),
    element('div', {class: 'task-row-main'}, element('strong', {}, `${projectName} · ${job.title}`),
      element('p', {class: 'muted'}, `${taskCategoryName(job.kind)} · ${jobStatuses[job.status] || '未知状态'}${job.child_count ? ` · 含 ${job.child_count} 个子任务` : ''} · ${job.message}`),
      jobProgressBar(job),
      element('p', {class: 'muted task-row-time'}, `发起时间：${new Date(job.created_at).toLocaleString()}`)),
    actions(button('查看', () => openChildTask(job.id), 'secondary'),
      button('查看进度', () => openProgress(job.id)),
      job.status === 'running' ? button('终止', () => cancelJob(job.id), 'danger', state.busy) : null,
      button('删除', () => deleteJobs([job.id]), 'danger', !terminal || state.busy)));
}

async function cancelJob(id) {
  if (!window.confirm('确定终止这个正在执行的任务吗？已保存的内容不会丢失。')) return;
  setBusy('正在终止任务…');
  try {
    const result = await post(`/generation-jobs/${id}/cancel`, {});
    notify(result.cancelled ? '任务已终止。' : '任务已经结束，无需终止。');
    await loadJobs();
  } catch (error) {
    notify(`终止失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

async function deleteJobs(ids) {
  const unique = [...new Set(ids)];
  if (!unique.length || state.busy) return;
  const what = unique.length === 1 ? '这条任务记录' : `选中的 ${unique.length} 条任务记录`;
  if (!window.confirm(`确定删除${what}吗？删除后不可恢复；已保存的小说内容不受影响。`)) return;
  setBusy('正在删除任务记录…');
  try {
    if (unique.length === 1) await api(`/generation-jobs/${unique[0]}`, {method: 'DELETE'});
    else await post('/generation-jobs/delete', {ids: unique});
    for (const id of unique) state.taskSelection.delete(id);
    jobList = jobList.filter(job => !unique.includes(job.id));
    state.tasksLoaded = false;
    notify(`已删除 ${unique.length} 条任务记录。`);
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  } finally {
    setBusy();
    renderJobSummary();
    void loadJobs();
  }
}

// 顶部一级导航与左侧上下子菜单：顶部选栏目，左栏显示该栏目的子菜单。
const topNavSections = [['library', 'open-library'],
  ['templates', 'character-templates'], ['plot-templates', 'plot-templates'],
  ['world-templates', 'world-templates'], ['faction-templates', 'faction-templates'],
  ['tasks', 'generation-tasks'], ['approvals', 'approval-center']];
const fileMenu = [['compose', '文件选题'], ['history', '历史选题'], ['setting', '设定补全']];

function activeSection() {
  const screen = state.screen;
    if (['tasks', 'progress'].includes(screen)) return 'tasks';
  if (screen === 'approvals') return 'approvals';
  if (screen === 'templates') return 'templates';
  if (screen === 'plot-templates') return 'plot-templates';
  if (screen === 'world-templates') return 'world-templates';
  if (screen === 'faction-templates') return 'faction-templates';
  // 项目页与回收站都属于书架栏目；未知状态也回落到书架，避免导航全暗。
  return 'library';
}

function renderJobSummary() {
  const active = state.taskMeta?.running ?? jobList.filter(job => job.status === 'running').length;
  $('generation-task-count').textContent = String(active);
  $('generation-task-count').setAttribute('aria-label', `${active} 个任务进行中`);
  $('generation-task-count').title = `${active} 个任务进行中`;
  renderTopNav();
  renderSectionMenu();
  const summary = $('task-summary');
  summary.hidden = true;
  summary.replaceChildren();
}

async function loadJobs(quiet = true) {
  if (!account || jobsLoading) return;
  const requestingAccount = account;
  const request = key('jobs');
  jobsLoading = true;
  const limit = state.taskPageSize;
  const filters = {category: [...state.taskCategoryFilter].join(',') || 'all', project_id: state.taskProjectId,
    status: [...state.taskStatusFilter].join(',') || 'all', limit, offset: (state.taskPage - 1) * limit,
    ...taskDateWindow()};
  try {
    let page = await api('/generation-jobs', {filters});
    if (account !== requestingAccount || !current('jobs', request)) return;
    if (!page.items.length && page.total > 0 && filters.offset > 0) {
      state.taskPage = Math.max(1, Math.ceil(page.total / limit));
      page = await api('/generation-jobs', {filters: {...filters, offset: (state.taskPage - 1) * limit}});
      if (account !== requestingAccount || !current('jobs', request)) return;
    }
    const changed = !state.tasksLoaded || state.tasksError || JSON.stringify(jobList) !== JSON.stringify(page.items);
    const completed = state.tasksLoaded && (page.completed || 0) > state.completedTotal;
    const previous = new Map(jobList.map(job => [job.id, job]));
    if (state.tasksLoaded) {
      for (const job of page.items) {
        if (job.kind === 'draft' && job.status === 'completed' &&
            previous.get(job.id)?.status !== 'completed') state.reviews.delete(job.resource_id);
      }
    }
    jobList = page.items;
    state.taskMeta = page;
    state.completedTotal = page.completed || 0;
    state.tasksLoaded = true;
    if (state.taskProjectId !== 'all' &&
        !(page.projects || []).some(row => String(row.project_id ?? 'unassigned') === String(state.taskProjectId))) {
      state.taskProjectId = 'all';
      state.taskPage = 1;
    }
    if (state.tasksError && state.screen === 'tasks') notify();
    state.tasksError = null;
    if (completed) { notify('任务完成，请去任务中心查看。', '', 3000); void loadApprovals(); }
    renderJobSummary();
    if (changed && (state.screen === 'tasks' || (state.screen === 'progress' && consistencyProgress) ||
        (state.screen === 'project' && state.tab === 'consistency' && state.consistencyReport?.issues.some(issue => issue.repair_job_id)))) render();
  } catch (error) {
    if (account === requestingAccount) {
      state.tasksError = error.message;
      if (state.screen === 'tasks') render();
      if (!quiet) notify(`任务列表读取失败：${error.message}`, 'error');
    }
  } finally { if (account === requestingAccount) jobsLoading = false; }
}

function recordJob(job) {
  key('jobs');
  jobList = [job, ...jobList.filter(item => item.id !== job.id)];
  renderJobSummary();
  if (state.screen === 'tasks') render();
  void loadJobs();
}

function renderTopNav() {
  const section = activeSection();
  for (const [name, id] of topNavSections) {
    const node = $(id);
    if (node) node.setAttribute('aria-current', name === section ? 'page' : 'false');
  }
}

function sectionMenuItem(label, current, click, count) {
  return element('button', {type: 'button', class: 'section-menu-item',
    'aria-current': current ? 'page' : null, click},
  element('span', {}, label),
  count == null ? null : element('span', {class: 'section-menu-count'}, String(count)));
}

function renderSectionMenu() {
  const nav = $('section-submenu');
  const section = activeSection();
  const onShelf = section === 'library';
  // 项目书架由主内容区 libraryView 承载；隐藏旧的侧栏书架块。
  nav.hidden = onShelf || ['templates', 'plot-templates', 'world-templates', 'faction-templates'].includes(section);
  $('library-block').hidden = true;
  if (onShelf || ['templates', 'plot-templates', 'world-templates', 'faction-templates'].includes(section)) {
    nav.replaceChildren();
    return;
  }
  const items = [];
  if (section === 'files') {
    const current = state.screen === 'document-report' ? 'history'
      : state.screen === 'setting-report' ? 'setting' : state.fileSection;
    for (const [name, label] of fileMenu) items.push(sectionMenuItem(label, name === current, () => openFileSection(name)));
  } else if (section === 'tasks') {
    const counts = state.taskMeta?.counts?.category || {};
    for (const [kind, title] of taskCategories.filter(([key]) => key !== 'other' || counts.other)) {
      const current = state.taskCategoryFilter.size ? state.taskCategoryFilter.has(kind) : kind === 'all';
      items.push(sectionMenuItem(title, current, () => openTasks(kind), counts[kind] || 0));
    }
  } else {
    items.push(sectionMenuItem('待审批', true, openApprovals, state.approvals?.counts?.total ?? 0));
  }
  nav.replaceChildren(...items);
}

function openFileSection(name) {
  if (name === 'compose') return openTrends();
  stopProgress();
  state.fileSection = name;
  state.screen = 'trends';
  if (name === 'history' && state.documentHistory === null) void loadDocumentHistory();
  if (name === 'setting' && state.settingHistory === null) void loadSettingHistory();
  render();
}

const sameSet = (left, right) => left.size === right.size && [...left].every(value => right.has(value));

function openTasks(category = undefined, projectId = state.taskProjectId) {
  stopProgress();
  const categories = category === undefined ? state.taskCategoryFilter
    : category === 'all' ? new Set() : new Set([category]);
  if (!sameSet(categories, state.taskCategoryFilter) || String(projectId) !== String(state.taskProjectId)) {
    state.taskPage = 1;
  }
  state.taskCategoryFilter = categories;
  state.taskProjectId = projectId;
  state.openTaskFilter = null;
  state.screen = 'tasks';
  render();
  void loadJobs(false);
}

function updateApprovalCount() {
  const total = (state.approvals?.entity_reviews || []).length;
  $('approval-count').textContent = String(total);
  $('approval-count').setAttribute('aria-label', `${total} 项待审批`);
}

async function loadApprovals(quiet = true) {
  if (!account || state.approvalsLoading) return;
  state.approvalsLoading = true;
  try {
    state.approvals = await api('/approvals');
    const validKeys = new Set([
      ...(state.approvals.entity_reviews || []).map(item => approvalKey('entity', item.id)),
      ...(state.approvals.consistency_issues || []).map(item => approvalKey('consistency', item.id)),
    ]);
    state.approvalSelection = new Set([...state.approvalSelection].filter(key => validKeys.has(key)));
    updateApprovalCount();
    if (state.screen === 'approvals') render();
  } catch (error) {
    if (!quiet) notify(`审批列表读取失败：${error.message}`, 'error');
    if (state.screen === 'approvals') {
      state.approvals = {entity_reviews: [], consistency_issues: [], counts: {total: 0}};
      render();
    }
  } finally {
    state.approvalsLoading = false;
  }
}

function openApprovals() {
  stopProgress();
  state.screen = 'approvals';
  state.approvalSelection = new Set();
  render();
  void loadApprovals(false);
}

function openLibrary() {
  stopProgress();
  state.project = null;
  state.screen = 'project';
  state.tab = 'overview';
  state.projectError = null;
  renderLibrary();
  render();
}

const projectRouteTabs = ['overview', 'characters', 'workshop', 'chapters', 'outline', 'health',
  'bookconsistency', 'humanize', 'reader', 'foreshadows', 'misc', 'consistency'];

function parseAppRoute(pathname = location.pathname) {
  const parts = pathname.replace(/^\/+|\/+$/g, '').split('/').filter(Boolean)
    .map(part => { try { return decodeURIComponent(part); } catch { return part; } });
  if (!parts.length || parts[0] === 'library') return {kind: 'library'};
  if (parts[0] === 'project' && /^\d+$/.test(parts[1] || '')) {
    return {kind: 'project', projectId: Number(parts[1]),
      tab: projectRouteTabs.includes(parts[2]) ? parts[2] : 'overview'};
  }
  if (parts[0] === 'tasks' && parts[1] === 'progress' && parts[2]) {
    return {kind: 'progress', jobId: parts[2]};
  }
  if (parts[0] === 'tasks') return {kind: 'tasks'};
  if (parts[0] === 'approvals') return {kind: 'approvals'};
  if (parts[0] === 'trash') return {kind: 'trash'};
  if (parts[0] === 'new-novel') return {kind: 'new-novel'};
  if (parts[0] === 'templates') return {kind: 'template', template: parts[1] || 'characters'};
  if (parts[0] === 'files') return {kind: 'files', section: parts[1] || 'compose'};
  return {kind: 'library'};
}

function routePathForState() {
  if (!account) return null;
  if (state.screen === 'project') {
    return state.project ? `/project/${state.project.id}/${state.tab || 'overview'}` : '/library';
  }
  if (state.screen === 'tasks') return '/tasks';
  if (state.screen === 'progress') return progressId ? `/tasks/progress/${encodeURIComponent(progressId)}` : '/tasks';
  if (state.screen === 'approvals') return '/approvals';
  if (state.screen === 'trash') return '/trash';
  if (state.screen === 'new-novel') return '/new-novel';
  if (state.screen === 'templates') return '/templates/characters';
  if (state.screen === 'plot-templates') return '/templates/plots';
  if (state.screen === 'world-templates') return '/templates/worlds';
  if (state.screen === 'faction-templates') return '/templates/factions';
  if (state.screen === 'trends') return `/files/${state.fileSection || 'compose'}`;
  if (state.screen === 'document-report') return '/files/history';
  if (state.screen === 'setting-report') return '/files/setting';
  return null;
}

function syncBrowserRoute() {
  if (!account || !routeReady || routeSuppressPush) return;
  const path = routePathForState();
  if (!path || path === location.pathname) return;
  history.pushState({}, '', path);
}

async function applyAppRoute(route, options = {}) {
  if (!account) return;
  if (route.kind === 'project') {
    if (!state.projects.some(project => project.id === route.projectId)) {
      if (!options.initial) notify('这部小说不存在，已返回项目书架。', 'error');
      openLibrary();
      return;
    }
    if (state.screen === 'project' && state.project?.id === route.projectId) {
      if (state.tab !== route.tab) await activate(route.tab);
      return;
    }
    await openProject(route.projectId, {forceTab: route.tab});
    return;
  }
  if (route.kind === 'progress') {
    if (route.jobId) await openProgress(route.jobId);
    else openTasks();
    return;
  }
  if (route.kind === 'tasks') { openTasks(); return; }
  if (route.kind === 'approvals') { openApprovals(); return; }
  if (route.kind === 'trash') { openTrash(); return; }
  if (route.kind === 'new-novel') { openWizard(); return; }
  if (route.kind === 'template') {
    const open = {characters: openCharacterTemplateLibrary, plots: openPlotTemplateLibrary,
      worlds: openWorldTemplateLibrary, factions: openFactionTemplateLibrary}[route.template];
    if (open) open();
    else openLibrary();
    return;
  }
  if (route.kind === 'files') { openFileSection(['compose', 'history', 'setting'].includes(route.section)
    ? route.section : 'compose'); return; }
  openLibrary();
}

function libraryView() {
  if (state.libraryError) {
    return empty('暂时打不开书架', '连接恢复后刷新，即可继续上次的创作。',
      button('刷新书架', () => loadLibrary(), 'primary'));
  }
  const allProjects = state.projects || [];
  const ownerNames = new Map(allProjects.map(project => [String(project.account_id ?? 'unassigned'), projectOwner(project)]));
  if (state.libraryOwner !== 'all' && !ownerNames.has(state.libraryOwner)) state.libraryOwner = 'all';
  const projects = allProjects.filter(project => !account?.is_admin || state.libraryOwner === 'all' ||
    String(project.account_id ?? 'unassigned') === state.libraryOwner);
  const ownerSelect = account?.is_admin ? element('label', {class: 'control library-view-owner'}, '所属账号',
    element('select', {'aria-label': '按所属账号筛选小说', change: event => {
      state.libraryOwner = event.target.value;
      renderLibrary();
      render();
    }}, element('option', {value: 'all'}, '全部账号'),
    ...[...ownerNames].map(([id, name]) => element('option', {value: id,
      selected: state.libraryOwner === id}, name)))) : null;
  const cards = projects.map(project => {
    const name = project.title || '未命名小说';
    const subtitle = [project.genre || '小说', project.imported_from ? '导入' : '',
      project.is_public ? '已公开' : ''].filter(Boolean).join(' · ');
    return element('button', {type: 'button', class: 'library-card', title: `${name} · ${subtitle}`,
      disabled: state.busy, click: () => openProject(project.id)},
    element('span', {class: 'library-card-mark', 'aria-hidden': 'true'}, Array.from(name)[0]),
    element('span', {class: 'library-card-copy'}, element('strong', {}, name), element('small', {}, subtitle)));
  });
  return stack(
    panel('项目书架', muted(projects.length ? `共 ${projects.length} 本小说，点开任意一本继续创作。` : '还没有小说项目。'),
      actions(button('＋ 创作工作台', openWizard, 'primary'), ownerSelect,
        button('草稿箱', openNovelDraftBox, 'secondary'),
        button('导入 TXT', importNovelDialog, 'secondary'),
        button('回收站', openTrash, 'secondary'),
        button('刷新', () => loadLibrary(), 'secondary'))),
    projects.length ? element('div', {class: 'library-grid'}, ...cards)
      : empty('开始一本新小说', '先和世界观助手聊聊，也可以从左侧打开已有项目。',
        actions(button('创作工作台', openWizard, 'primary'), button('草稿箱', openNovelDraftBox, 'secondary'),
          button('导入 TXT', importNovelDialog, 'secondary'))));
}

async function decideEntityApproval(item, action) {
  try {
    await post(`/writing/projects/${item.project_id}/entity-reviews/${item.id}/${action}`, {});
    notify(action === 'approve' ? `已通过并写入档案：${item.name}` : `已忽略：${item.name}`);
    state.entityReviews = null;
    state.approvals = null;
    await loadApprovals();
  } catch (error) {
    notify(`审批失败：${error.message}`, 'error');
  }
}

function approvalKey(kind, id) {
  return `${kind}:${id}`;
}

function approvalSelectionCount() {
  return state.approvalSelection.size;
}

function selectedEntityApprovals() {
  return (state.approvals?.entity_reviews || []).filter(item =>
    state.approvalSelection.has(approvalKey('entity', item.id)));
}

function selectedConsistencyApprovals() {
  return (state.approvals?.consistency_issues || []).filter(item =>
    state.approvalSelection.has(approvalKey('consistency', item.id)));
}

function toggleApprovalSelection(kind, id, checked) {
  const key = approvalKey(kind, id);
  if (checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
  render();
}

function selectApprovalGroup(items, kind, checked) {
  for (const item of items) {
    const key = approvalKey(kind, item.id);
    if (checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
  }
  render();
}

function selectAllApprovals(checked) {
  const data = state.approvals || {};
  for (const item of data.entity_reviews || []) {
    const key = approvalKey('entity', item.id);
    if (checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
  }
  for (const item of data.consistency_issues || []) {
    const key = approvalKey('consistency', item.id);
    if (checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
  }
  render();
}

async function batchApprove(action) {
  if (state.approvalsBusy) return;
  const entities = selectedEntityApprovals();
  const consistency = selectedConsistencyApprovals();
  if (!entities.length && !consistency.length) return;
  state.approvalsBusy = true;
  render();
  const requests = [
    ...entities.map(item => post(
      `/writing/projects/${item.project_id}/entity-reviews/${item.id}/${action}`, {})),
    ...(action === 'reject' ? consistency.map(item => post(
      `/approvals/consistency/${item.id}/status`, {status: 'rejected'})) : []),
  ];
  const results = await Promise.allSettled(requests);
  let ok = results.filter(result => result.status === 'fulfilled').length;
  let failed = results.length - ok;
  if (action === 'approve' && consistency.length) {
    const groups = new Map();
    for (const item of consistency) {
      const key = `${item.project_id}:${item.job_id}`;
      if (!groups.has(key)) groups.set(key, {project_id: item.project_id, job_id: item.job_id, items: []});
      groups.get(key).items.push(item);
    }
    for (const group of groups.values()) {
      try {
        const job = await post(
          `/writing/projects/${group.project_id}/consistency/${group.job_id}/repairs/tasks`,
          {issue_indexes: group.items.map(item => item.issue_index)});
        recordJob(job);
        ok += group.items.length;
      } catch (error) {
        failed += group.items.length;
      }
    }
  }
  if (consistency.length && !requests.length && !entities.length && action === 'approve' && !ok) {
    failed = consistency.length;
  }
  state.approvalsBusy = false;
  notify(`批量${action === 'approve' ? '通过' : '忽略'}：成功 ${ok} 项${failed ? `，失败 ${failed} 项` : ''}。`,
    failed ? 'error' : 'info');
  state.entityReviews = null;
  state.approvals = null;
  await loadApprovals();
}

async function decideConsistencyApproval(item, action) {
  try {
    if (action === 'reject') {
      await post(`/approvals/consistency/${item.id}/status`, {status: 'rejected'});
      notify('已忽略该修复意见。');
    } else {
      const url = `/writing/projects/${item.project_id}/consistency/${item.job_id}/issues/${item.issue_index}/repair/tasks`;
      const body = {suggestion: item.issue?.suggestion || ''};
      lastRepairRequest = {url, body};
      const job = await post(url, body);
      recordJob(job);
      notify('已采纳修复意见，修复任务已进入任务中心；修复失败会退回审批中心。');
    }
    state.approvals = null;
    await loadApprovals();
  } catch (error) {
    notify(`审批失败：${error.message}`, 'error');
  }
}

function approvalEntityCard(item) {
  const details = item.details || {};
  const checked = state.approvalSelection.has(approvalKey('entity', item.id));
  const check = element('input', {type: 'checkbox', checked,
    'aria-label': `选择 ${item.name}`});
  check.addEventListener('change', () => toggleApprovalSelection('entity', item.id, check.checked));
  return element('article', {class: 'approval-item'},
    element('div', {class: 'approval-item-head'},
      check,
      element('strong', {}, item.name),
      pill(item.entity_type === 'character' ? '新角色' : '新势力'),
      pill(item.project_title || '未命名小说'),
      item.chapter_number ? pill(`第 ${item.chapter_number} 章`) : null),
    details.summary ? prose(details.summary) : muted('正文识别到的新实体，暂无简介。'),
    item.evidence?.length ? element('blockquote', {class: 'prose consistency-quote'}, item.evidence[0].quote) : null,
    actions(button('通过并写入档案', () => decideEntityApproval(item, 'approve'), 'primary'),
      button('忽略', () => decideEntityApproval(item, 'reject'), 'secondary')));
}

function approvalConsistencyCard(item) {
  const issue = item.issue || {};
  const checked = state.approvalSelection.has(approvalKey('consistency', item.id));
  const check = element('input', {type: 'checkbox', checked,
    'aria-label': `选择修复意见：${issue.title || item.id}`});
  check.addEventListener('change', () => toggleApprovalSelection('consistency', item.id, check.checked));
  const categories = {plot: '剧情偏移', character: '人物偏移', world: '设定冲突', continuity: '章节衔接'};
  return element('article', {class: 'approval-item'},
    element('div', {class: 'approval-item-head'}, check,
      element('strong', {}, issue.title || '一致性修复意见'),
      pill(categories[issue.category] || '一致性问题'),
      pill(issue.severity === 'major' ? '主要问题' : '细节建议', true),
      item.chapter_numbers?.length ? pill(`第 ${item.chapter_numbers.join('、')} 章`) : null),
    issue.explanation ? prose(`偏移说明：${issue.explanation}`) : null,
    issue.suggestion ? prose(`修复建议：${issue.suggestion}`) : null,
    issue.evidence?.length ? element('blockquote', {class: 'prose consistency-quote'}, issue.evidence[0].quote) : null,
    actions(button('采纳并修复', () => decideConsistencyApproval(item, 'approve'), 'primary'),
      button('忽略', () => decideConsistencyApproval(item, 'reject'), 'secondary')));
}

function approvalsView() {
  const data = state.approvals;
  if (!data) return stack(panel('审批中心', muted('正在读取待审批任务…')));
  const entities = data.entity_reviews || [];
  const consistency = [];  // 一致性核对已移除，历史数据不再在审批台展示
  const books = new Map();
  const bookGroup = item => {
    const key = String(item.project_id || 'unknown');
    if (!books.has(key)) books.set(key, {title: item.project_title || '未命名小说', entities: [], consistency: []});
    return books.get(key);
  };
  for (const item of entities) bookGroup(item).entities.push(item);
  for (const item of consistency) bookGroup(item).consistency.push(item);
  const bookSections = [...books.values()].map(group => {
    const all = [...group.entities, ...group.consistency];
    const allSelected = all.every(item => state.approvalSelection.has(
      approvalKey(group.entities.includes(item) ? 'entity' : 'consistency', item.id)));
    const groupCheck = element('input', {type: 'checkbox', checked: allSelected,
      'aria-label': `选择《${group.title}》全部待审批`});
    groupCheck.addEventListener('change', () => {
      for (const item of group.entities) {
        const key = approvalKey('entity', item.id);
        if (groupCheck.checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
      }
      for (const item of group.consistency) {
        const key = approvalKey('consistency', item.id);
        if (groupCheck.checked) state.approvalSelection.add(key); else state.approvalSelection.delete(key);
      }
      render();
    });
    return panel(`书籍 · ${group.title}（${all.length}）`, stack(
      element('label', {class: 'approval-select-all'}, groupCheck, `选择本书全部（${all.length} 项）`),
      muted('角色/势力通过后写入档案；一致性修复意见采纳后会直接开始修复任务。'),
      ...group.entities.map(approvalEntityCard),
      ...group.consistency.map(approvalConsistencyCard)));
  });
  const selectedCount = approvalSelectionCount();
  return element('div', {class: 'approval-center'}, stack(
    panel('审批中心', stack(
      muted('这里按书籍集中处理需要人工确认的任务：新角色/势力与一致性修复意见。'),
      actions(button('刷新审批', () => loadApprovals(false), 'secondary'),
        button('全选', () => selectAllApprovals(true), 'secondary', !data.counts?.total),
        button('清空选择', () => selectAllApprovals(false), 'secondary', !selectedCount),
        button(`批量通过${selectedCount ? `（${selectedCount}）` : '所选'}`, () => batchApprove('approve'), 'primary',
          !selectedCount || state.approvalsBusy),
        button(`批量忽略${selectedCount ? `（${selectedCount}）` : '所选'}`, () => batchApprove('reject'), 'secondary',
          !selectedCount || state.approvalsBusy)),
      data.counts?.total ? muted(`当前共 ${data.counts.total} 项待审批，涉及 ${books.size} 本书。`) : null)),
    ...bookSections,
    !bookSections.length ? panel('书籍审批（0）', muted('暂无待审批的角色、势力或一致性修复意见。')) : null));
}

// 任务中心筛选下拉：一个触发器 + 一个浮层。种类/状态可多选，日期为预设单选。
function taskFilterOption(label, checked, count, change) {
  return element('label', {class: 'task-filter-option'},
    element('input', {type: 'checkbox', checked: checked || null, change}),
    element('span', {class: 'task-filter-option-text'}, label),
    count == null ? null : element('span', {class: 'task-filter-option-count'}, String(count)));
}

function taskFilterDropdown(name, label, summary, options, footer = null) {
  const open = state.openTaskFilter === name;
  const trigger = element('button', {type: 'button', class: 'task-filter-trigger',
    'aria-expanded': String(open), 'aria-controls': `task-filter-${name}`, title: summary,
    click: event => {
      event.stopPropagation();
      state.openTaskFilter = open ? null : name;
      render();
    }},
  element('span', {class: 'task-filter-trigger-text'}, summary),
  element('span', {class: 'task-filter-caret', 'aria-hidden': 'true'}, '▾'));
  return element('section', {class: `task-filter-group ${name}`},
    element('strong', {class: 'task-filter-label'}, label),
    element('div', {class: 'task-filter-dropdown'}, trigger,
      element('div', {id: `task-filter-${name}`, class: 'task-filter-menu', 'aria-label': label, hidden: !open},
        ...options, footer)));
}

function taskCategoryDropdown(categoryCounts) {
  const selected = state.taskCategoryFilter;
  const rows = taskCategories.filter(([key]) => key !== 'all' && (key !== 'other' || categoryCounts.other));
  const changed = () => { state.taskPage = 1; render(); void loadJobs(false); };
  const options = rows.map(([key, title]) => taskFilterOption(title, selected.has(key), categoryCounts[key] || 0, () => {
    if (selected.has(key)) selected.delete(key); else selected.add(key);
    changed();
  }));
  const footer = element('div', {class: 'task-filter-menu-actions'},
    button('全选', () => { rows.forEach(([key]) => selected.add(key)); changed(); }, 'secondary', !rows.length),
    button('清空', () => { selected.clear(); changed(); }, 'secondary', !selected.size));
  const summary = selected.size ? rows.filter(([key]) => selected.has(key)).map(([, title]) => title).join('、')
    : `全部任务（${categoryCounts.all || 0}）`;
  return taskFilterDropdown('category', '种类', summary, options, footer);
}

function taskStatusDropdown(statusCounts) {
  const selected = state.taskStatusFilter;
  const changed = () => { state.taskPage = 1; render(); void loadJobs(false); };
  const options = taskStatusChoices.map(([key, title]) => taskFilterOption(title, selected.has(key), statusCounts[key] || 0, () => {
    if (selected.has(key)) selected.delete(key); else selected.add(key);
    changed();
  }));
  const footer = element('div', {class: 'task-filter-menu-actions'},
    button('全部状态', () => { selected.clear(); changed(); }, 'secondary', !selected.size));
  const summary = selected.size ? taskStatusChoices.filter(([key]) => selected.has(key)).map(([, title]) => title).join('、')
    : `全部状态（${statusCounts.all || 0}）`;
  return taskFilterDropdown('status', '生成状态', summary, options, footer);
}

function taskDateDropdown() {
  const choose = preset => {
    state.taskDatePreset = preset;
    state.taskPage = 1;
    state.openTaskFilter = null;
    render();
    void loadJobs(false);
  };
  const options = taskDateChoices.map(([value, title]) => element('button', {type: 'button',
    class: 'task-filter-choice', 'aria-pressed': String(state.taskDatePreset === value),
    click: () => choose(value)}, title));
  options.push(element('label', {class: 'task-filter-custom'}, element('span', {}, '自定义日期'),
    element('input', {type: 'date', class: 'task-date-input', value: state.taskDate || localDateString(new Date()),
      change: event => {
        if (!event.target.value) return;
        state.taskDate = event.target.value;
        choose('custom');
      }})));
  const summary = state.taskDatePreset === 'custom' ? `自定义：${state.taskDate}`
    : (taskDateChoices.find(([value]) => value === state.taskDatePreset)?.[1] || '今天');
  return taskFilterDropdown('date', '日期', summary, options);
}

function taskCenterView() {
  const projectId = state.taskProjectId;
  const meta = state.taskMeta || {
    items: [], total: 0, offset: 0, has_more: false, running: 0,
    counts: {category: {}, category_running: {}, project: {}, status: {}},
  };
  const categoryCounts = meta.counts?.category || {};
  const projectCounts = meta.counts?.project || {};
  const statusCounts = meta.counts?.status || {};
  const pageJobs = jobList;
  const totalPages = Math.max(1, Math.ceil(meta.total / state.taskPageSize));
  state.taskPage = Math.min(Math.max(1, state.taskPage), totalPages);
  const offset = meta.offset || 0;
  const projectFilters = element('nav', {class: 'task-project-filters', 'aria-label': '小说'},
    taskProjectOptions().map(([id, title]) => {
      const count = projectCounts[id] || 0;
      return element('button', {type: 'button', class: 'button secondary', 'data-task-project': id,
        'aria-pressed': String(String(projectId) === String(id)), title: `${title}（${count} 项任务）`,
        click: () => openTasks(undefined, id)},
      `${title}（${count}）`);
    }));
  const categoryLabel = state.taskCategoryFilter.size
    ? taskCategories.filter(([key]) => state.taskCategoryFilter.has(key)).map(([, title]) => title).join('、')
    : '全部任务';
  const emptyMessage = !state.tasksLoaded && !state.tasksError ? '正在读取任务…' :
    state.tasksError ? '暂时无法读取任务，请点击刷新任务重试。' :
    state.taskStatusFilter.size === 1 && state.taskStatusFilter.has('running')
      ? '此分类暂无正在生成的任务，可切换「全部状态」查看历史任务。' : '此分类暂无符合条件的任务。';
  const filterGroup = (label, content, extraClass = '') => element('section', {class: `task-filter-group${extraClass ? ` ${extraClass}` : ''}`},
    element('strong', {class: 'task-filter-label'}, label), content);
  const taskList = element('div', {class: 'task-list', tabindex: '0', 'aria-label': '任务列表'},
    ...(pageJobs.length ? pageJobs.map(jobRow) : [muted(emptyMessage)]));
  const deletable = pageJobs.filter(job => ['completed', 'failed'].includes(job.status));
  const selectedCount = state.taskSelection.size;
  const selectionBar = actions(
    button('全选本页', () => {
      deletable.forEach(job => state.taskSelection.add(job.id));
      render();
    }, 'secondary', !deletable.length),
    button('清空选择', () => { state.taskSelection.clear(); render(); }, 'secondary', !selectedCount),
    button(`删除所选（${selectedCount}）`, () => deleteJobs([...state.taskSelection]), 'danger',
      !selectedCount || state.busy),
    muted('生成中的任务完成后才能删除；删除记录不影响已保存的小说内容。'));
  const pageSizes = element('select', {'aria-label': '每页任务数', change: event => {
    state.taskPageSize = Number(event.target.value);
    state.taskPage = 1;
    render();
    void loadJobs(false);
  }}, [5, 10, 20].map(size => element('option', {value: size, selected: state.taskPageSize === size}, `每页 ${size} 条`)));
  const pagination = element('nav', {class: 'paging task-pagination', 'aria-label': '任务分页'},
    element('span', {'aria-live': 'polite'}, `共 ${meta.total} 条 · ${meta.total ? offset + 1 : 0}–${offset + pageJobs.length} 条`),
    actions(pageSizes,
      button('上一页', () => { state.taskPage -= 1; render(); void loadJobs(false); }, 'secondary', state.taskPage === 1),
      element('span', {'aria-current': 'page'}, `第 ${state.taskPage} / ${totalPages} 页`),
      button('下一页', () => { state.taskPage += 1; render(); void loadJobs(false); }, 'secondary',
        state.taskPage >= totalPages || !meta.has_more)));
  const taskProgress = panel(`任务中心 · ${categoryLabel} · ${taskProjectName(projectId)}`, element('div', {class: 'task-panel-body'},
    element('div', {class: 'task-list-description'},
      muted('汇总当前账号所有小说的后台任务，每 4 秒自动更新；点击查看进度后可查看实时内容和生成结果。'),
      state.tasksError ? prose(`任务刷新失败：${state.tasksError}。下方保留上次读取的任务。`) : null),
    selectionBar,
    taskList,
    pagination
  ), `共 ${statusCounts.all || 0} 项任务，${statusCounts.running || 0} 项正在生成。`,
  button('刷新任务', () => loadJobs(false)));
  taskProgress.classList.add('task-progress-panel');
  return element('div', {class: 'task-center-layout'},
    filterGroup('小说目录', projectFilters, 'task-project-filter-group'),
    element('div', {class: 'task-center-main'},
      element('div', {class: 'task-filter-row'},
        taskCategoryDropdown(categoryCounts), taskStatusDropdown(statusCounts), taskDateDropdown()),
      taskProgress));
}

function briefCheckPanel(check) {
  const missingStages = (check.missing_stages || []).map(index => `阶段${index}`).join('、');
  const missingEvents = check.missing_events || [];
  const forbidden = check.forbidden_hits || [];
  const missingCast = check.missing_cast || [];
  return panel('规划简报对照', stack(
    element('div', {class: 'hero-meta'},
      pill(`阶段覆盖 ${check.stage_covered ?? 0}/${check.stage_count ?? 0}`),
      check.cast_expected ? pill(`角色接入 ${check.cast_attached ?? 0}/${check.cast_expected}`) : null,
      check.failed ? pill('有未命中项', true) : pill('全部命中')),
    missingStages ? prose(`缺节点阶段：${missingStages}`) : null,
    missingEvents.length ? prose(`未出现的必含事件：${missingEvents.join('；')}`) : null,
    forbidden.length ? prose(`出现禁止内容：${forbidden.join('；')}`) : null,
    missingCast.length ? prose(`节点未点名的必出场角色：${missingCast.join('、')}`) : null,
    check.failed ? muted('可重写本卷，或按提示手动调整大纲；本次结果仍已保存。') : null));
}

function briefCheckText(check) {
  const parts = [`阶段覆盖 ${check.stage_covered ?? 0}/${check.stage_count ?? 0}`];
  if (check.missing_stages?.length) parts.push(`缺阶段 ${check.missing_stages.map(index => `阶段${index}`).join('、')}`);
  if (check.missing_events?.length) parts.push(`未出现必含事件 ${check.missing_events.join('；')}`);
  if (check.forbidden_hits?.length) parts.push(`禁止内容 ${check.forbidden_hits.join('；')}`);
  if (check.cast_expected) parts.push(`角色接入 ${check.cast_attached ?? 0}/${check.cast_expected}`);
  if (check.missing_cast?.length) parts.push(`节点未点名 ${check.missing_cast.join('、')}`);
  return parts.join('；');
}

const PLAN_FLOW = [
  {id: 'direction', label: '方向', kinds: ['outline_directions', 'outline_adopt']},
  {id: 'skeleton', label: '骨架', kinds: ['outline_skeleton']},
  {id: 'requirements', label: '需求单', kinds: ['outline_requirements']},
  {id: 'brief', label: '简报', kinds: ['outline_brief']},
  {id: 'outline', label: '大纲', kinds: ['outline']},
];
const PLAN_TASK_KINDS = ['outline_directions', 'outline_adopt', 'outline_skeleton', 'outline_requirements',
  'outline_brief'];
const PLAN_TASK_STAGE = {outline_directions: 'direction', outline_adopt: 'direction',
  outline_skeleton: 'skeleton', outline_requirements: 'requirements', outline_brief: 'brief'};

const DEFAULT_TASK_FLOW = ['准备资料', '生成', '校验', '保存'];
const TASK_FLOWS = {
  worldbuilding: ['读取设定', '生成世界观', '生成势力', '生成主角', '保存'],
  outline: ['准备资料', '生成大纲', '对照简报', '保存'],
  characters: ['读取资料', '生成角色', '校验', '保存'],
  cast_factions: ['读取需求', '生成势力', '校验', '保存'],
  cast_characters: ['读取需求', '生成角色', '校验', '保存'],
  draft: ['读取上下文', '生成正文', '校验', '保存'],
  plan: ['读取大纲', '逐章规划', '校验', '保存'],
  plan_chapter: ['读取大纲', '生成章节规划', '校验', '保存'],
  draft_chapter: ['读取上下文', '生成正文', '校验', '保存'],
  batch_draft: ['准备', '逐章生成', '汇总'],
  review: ['读取正文', '审读', '汇总报告'],
  reader_panel: ['读取章节', '读者独立评审', '汇总建议'],
  reader_review: ['只读章节', '独立评审', '输出意见'],
  consistency: ['读取章节', '抽取事实', '核对', '生成报告'],
  consistency_repair: ['读取问题', '修复正文', '校验', '保存'],
  consistency_stage: ['读取章节', '抽取事实', '保存'],
  chapter_conformance: ['读取契约', '核对章节', '生成报告'],
  humanize: ['扫描', '改写', '校验', '保存'],
  humanize_batch: ['扫描', '逐章改写', '汇总'],
  health_fix: ['体检', '修复', '校验', '保存'],
  character_progress: ['读取正文', '提取进展', '校验', '保存'],
  style_baseline: ['读取样章', '归纳文风', '保存'],
  trends: ['抓取榜单', '过滤', '分析', '生成报告'],
  topics: ['抓取选题', '过滤', '分析', '生成报告'],
  setting: ['读取表单', '补全字段', '保存'],
  import: ['解析文本', '拆分章节', '保存'],
  character_template: ['读取角色', '分析构造', '保存到模板库'],
  character_template_batch: ['准备列表', '并行分析', '汇总'],
  character_template_extend: ['读取模板与补充', '重新分析', '保存扩展'],
  plot_template: ['读取剧情', '分析结构', '保存到模板库'],
  plot_template_batch: ['准备列表', '并行分析', '汇总'],
  faction_template: ['读取势力', '分析结构', '保存到模板库'],
  faction_template_batch: ['准备列表', '并行分析', '汇总'],
  world_template_analyze: ['读取世界', '分析设定', '保存到模板库'],
  world_template_batch: ['准备列表', '并行分析', '汇总'],
};

function taskFlowSteps(job) {
  if (job?.kind !== 'outline') {
    const index = planFlowIndex(job?.kind);
    if (index >= 0) return {steps: PLAN_FLOW.map(step => step.label), index};
  }
  const steps = TASK_FLOWS[job?.kind] || TASK_FLOWS[taskKindCategory(job?.kind)] || DEFAULT_TASK_FLOW;
  const current = job?.status === 'completed' ? steps.length - 1 : 1;
  return {steps, index: Math.min(Math.max(current, 0), steps.length - 1)};
}

function planFlowIndex(kind) {
  return PLAN_FLOW.findIndex(step => step.kinds.includes(kind));
}

function renderTaskFlow(job) {
  const flow = $('task-flow');
  if (!flow) return;
  flow.hidden = false;
  const {steps, index} = taskFlowSteps(job);
  $('task-flow-list').replaceChildren(...steps.map((label, position) => element('li', {
    class: position === index ? 'active' : (position < index ? 'done' : ''),
  }, label)));
  $('task-current').textContent = `${steps[index]} · ${jobStatuses[job?.status] || '进行中'}`;
  $('task-next').textContent = steps[index + 1] || '完成';
}

function planTaskProject(job) {
  return job.project_id || job.resource_id;
}

function planRetryPath(job) {
  const base = `/writing/projects/${planTaskProject(job)}/outline-plan`;
  return {
    outline_directions: `${base}/directions/tasks`,
    outline_adopt: `${base}/directions/adopt/tasks`,
    outline_skeleton: `${base}/skeleton/tasks`,
    outline_requirements: `${base}/requirements/tasks`,
    outline_brief: `${base}/brief/tasks`,
    cast_factions: `${base}/cast/factions/tasks`,
    cast_characters: `${base}/cast/characters/tasks`,
  }[job.kind];
}

function planTaskState(job, result) {
  const projectId = planTaskProject(job);
  const base = outlinePlanDraft?.projectId === projectId ? outlinePlanDraft : {};
  const meta = result?.plan || {};
  const state = {...base, projectId,
    volumeNumber: result?.volume_number || base.volumeNumber || meta.volume_number || 0,
    min: meta.target_word_min || base.min, max: meta.target_word_max || base.max};
  if (result?.candidates) state.candidates = result.candidates;
  if (result?.direction) state.direction = result.direction;
  if (result?.skeleton) state.skeleton = result.skeleton;
  if (result?.requirements) state.requirements = result.requirements;
  if (result?.brief) {
    state.brief = result.brief;
    state.plot_progression = result.plot_progression || '';
  }
  if (result?.must_cast) state.must_cast = result.must_cast;
  return state;
}

async function savePlanDraftFromJob(job, result) {
  const state = planTaskState(job, result);
  const stage = PLAN_TASK_STAGE[job.kind] || 'direction';
  const volume = result?.volume_number || state.volumeNumber || 0;
  try {
    const saved = await post(`/writing/projects/${planTaskProject(job)}/outline-plan/draft`, {
      volume_number: volume, stage, state});
    if (!saved.saved) {
      notify('草稿表还没有创建，请先执行 deployment/outline-plan-draft.sql。', 'error');
      return;
    }
    outlinePlanDraft = state;
    notify('规划草稿已保存，可随时继续。');
  } catch (error) {
    notify(`草稿保存失败：${error.message}`, 'error');
  }
}

function downloadJobResult(job, result) {
  const payload = JSON.stringify({kind: job.kind, title: job.title, result}, null, 2);
  const url = URL.createObjectURL(new Blob([payload], {type: 'application/json;charset=utf-8'}));
  const link = element('a', {href: url, download: `${job.kind || 'result'}-${job.id}.json`});
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function startPlanTask(path, payload, title) {
  action.close();
  setBusy(`正在提交${title}任务…`);
  try {
    const forceThinking = path.includes('/outline-plan/') && modelSupportsThinking(payload.model);
    const request = {...payload, thinking: forceThinking ? true : requestThinking(payload.model)};
    state.lastTask = {path, payload: request};
    const job = await post(path, request);
    recordJob(job);
    if (title === '大纲生成') state.planOutlineJob = job.id;
    notify(`${title}已提交，可在任务中心查看进度。`);
    await openProgress(job.id);
  } catch (error) {
    notify(`${title}提交失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

async function adoptPlanCandidate(job, result, candidate) {
  const state = planTaskState(job, result);
  state.direction = candidate;
  outlinePlanDraft = state;
  await savePlanDraftFromJob(job, {...result, direction: candidate});
  await startPlanTask(`/writing/projects/${state.projectId}/outline-plan/skeleton/tasks`, {
    volume_number: state.volumeNumber, target_word_min: state.min, target_word_max: state.max,
    direction: candidate, ...(state.model ? {model: state.model} : {}),
  }, '骨架生成');
}

function customPlanDirection(job, result) {
  openAction({
    title: '自定义方向',
    description: '写下你想走的方向，AI 会整理成可用的方向卡，再据此生成骨架。',
    submit: '整理方向',
    fields: [{name: 'custom_text', label: '自定义方向', type: 'textarea', maxlength: 3000, rows: 3,
      placeholder: '例如：我想让主角这次先输一次，代价是失去一个盟友'}],
    send: async data => {
      if (!data.custom_text.trim()) throw new Error('请填写自定义方向');
      const state = planTaskState(job, result);
      await startPlanTask(`/writing/projects/${state.projectId}/outline-plan/directions/adopt/tasks`, {
        volume_number: state.volumeNumber, target_word_min: state.min, target_word_max: state.max,
        custom_text: data.custom_text.trim(), ...(state.model ? {model: state.model} : {}),
      }, '自定义方向整理');
      return {};
    },
    success: () => ' ',
    after: () => {},
  });
}

function continuePlanSkeleton(job, result) {
  const state = planTaskState(job, result);
  outlinePlanDraft = {...state, skeleton: result.skeleton, direction: result.direction};
  outlineSkeletonDialog();
}

function continuePlanBrief(job, result) {
  const state = planTaskState(job, result);
  const mustCast = result.must_cast || [];
  outlinePlanDraft = {...state, brief: result.brief, must_cast: mustCast,
    precast: mustCast.map(item => ({character_id: item.character_id, name: item.name, role: item.role}))};
  outlineBriefDialog();
}

let planCandidateIndex = 0;
let planCandidateJobId = null;

function planDirectionCandidates(result) {
  return result?.candidates || (result?.direction ? [result.direction] : []);
}

function planResultBody(job, result, candidates) {
  if (job.kind === 'outline_directions' || job.kind === 'outline_adopt') {
    const candidate = candidates[planCandidateIndex] || candidates[0];
    if (!candidate) return [muted('没有可展示的方向。')];
    return [
      element('div', {class: 'hero-meta'}, pill(candidate.function || '方向'),
        pill(`候选 ${planCandidateIndex + 1}/${candidates.length}`)),
      element('strong', {}, candidate.headline || '未命名方向'),
      prose(candidate.main_conflict || ''),
      (candidate.basis || []).length
        ? muted(candidate.basis.map(item => `${item.dimension}：${item.detail}`).join('；')) : null,
      candidate.risk ? muted(`风险：${candidate.risk}`) : null,
    ];
  }
  if (job.kind === 'outline_skeleton') {
    const skeleton = result?.skeleton || {};
    return [
      prose(skeleton.theme || ''),
      ...(skeleton.stages || []).map(stage => prose(
        `阶段 ${stage.index}：${stage.goal} → ${stage.obstacle} → ${stage.result}`)),
    ];
  }
  if (job.kind === 'outline_requirements') {
    const requirements = result?.requirements || {};
    return [
      ...(requirements.characters || []).map(slot => prose(
        `${slot.slot} × ${slot.count}：${slot.function || '未写作用'}`)),
      ...(requirements.factions || []).map(item => prose(
        `${item.mode === 'new' ? '新建' : '复用'}势力：${item.name || ''}`)),
    ];
  }
  const brief = result?.brief || {};
  return [
    prose(`${brief.function || ''}：${brief.theme || ''}`),
    ...(brief.stages || []).map(stage => prose(`阶段 ${stage.index}：${stage.goal} → ${stage.result}`)),
    brief.must_cast?.length ? muted(`必出场角色：${brief.must_cast.map(item => item.name).join('、')}`) : null,
  ];
}

function planToolbar(job, result, candidates) {
  const items = [
    button('保存草稿', () => void savePlanDraftFromJob(job, result), 'secondary'),
    button('下载结果', () => downloadJobResult(job, result), 'secondary'),
  ];
  if (job.kind === 'outline_directions' || job.kind === 'outline_adopt') {
    items.push(button('自定义方向', () => customPlanDirection(job, result), 'secondary'));
    const candidate = candidates[planCandidateIndex] || candidates[0];
    items.push(button('采用此方向并生成骨架',
      () => candidate && void adoptPlanCandidate(job, result, candidate), 'primary', !candidate));
  } else if (job.kind === 'outline_skeleton') {
    items.push(button('编辑骨架并继续', () => continuePlanSkeleton(job, result), 'primary'));
  } else if (job.kind === 'outline_requirements') {
    items.push(button('编辑需求单并继续', () => continuePlanRequirements(job, result), 'primary'));
  } else {
    items.push(button('确认并生成大纲', () => continuePlanBrief(job, result), 'primary'));
  }
  return element('div', {class: 'plan-toolbar'}, ...items);
}

function inlineRequirementField(field) {
  if (field.type === 'checkbox') {
    return element('label', {class: 'inline-check'},
      element('input', {type: 'checkbox', name: field.name, checked: Boolean(field.value)}), field.label);
  }
  let input;
  if (field.type === 'select') {
    input = element('select', {name: field.name}, ...(field.choices || []).map(choice =>
      element('option', {value: choice.value, selected: choice.value === field.value ? true : null},
        choice.label)));
  } else if (field.type === 'textarea') {
    input = element('textarea', {name: field.name, rows: field.rows || 3,
      maxlength: field.maxlength || null}, field.value || '');
  } else if (field.type === 'number') {
    input = element('input', {type: 'number', name: field.name, value: field.value ?? '',
      min: field.min ?? null, max: field.max ?? null});
  } else {
    input = element('input', {type: 'text', name: field.name, value: field.value || '',
      maxlength: field.maxlength || null});
  }
  return element('label', {class: 'inline-field'}, element('span', {}, field.label), input);
}

function renderInlineRequirements(job, result) {
  const requirements = result?.requirements || {characters: [], factions: []};
  const fields = requirementFields(requirements);
  const pages = [
    {title: '角色槽位', fields: fields.filter(field => field.name.startsWith('cast_'))},
    {title: '势力需求', fields: fields.filter(field => field.name.startsWith('faction_'))},
    {title: '生成选项', fields: fields.filter(field => field.name === 'precast')},
  ];
  const form = element('form', {class: 'inline-requirements'});
  form.addEventListener('submit', event => event.preventDefault());
  const sections = pages.map((page, index) => {
    const section = element('section', {class: 'inline-req-page', hidden: index !== 0},
      ...page.fields.map(inlineRequirementField));
    form.append(section);
    return section;
  });
  let currentPage = 0;
  function show(index) {
    currentPage = index;
    sections.forEach((section, position) => { section.hidden = position !== index; });
    tabButtons.forEach((node, position) => {
      node.classList.toggle('primary', position === index);
      node.classList.toggle('secondary', position !== index);
    });
    pageLabel.textContent = `第 ${index + 1}/${pages.length} 页`;
  }
  const tabButtons = pages.map((page, index) => button(page.title, () => show(index),
    index === 0 ? 'primary' : 'secondary'));
  const pageLabel = element('span', {class: 'muted'}, '');
  const pager = element('div', {class: 'inline-req-pager'},
    ...tabButtons,
    button('上一页', () => show(Math.max(0, currentPage - 1)), 'secondary'),
    button('下一页', () => show(Math.min(pages.length - 1, currentPage + 1)), 'secondary'),
    pageLabel);
  show(0);
  const readData = () => {
    const data = {};
    form.querySelectorAll('[name]').forEach(input => {
      data[input.name] = input.type === 'checkbox' ? input.checked : input.value;
    });
    return data;
  };
  const submit = button('确认需求单并生成简报', async () => {
    const data = readData();
    const edited = collectRequirements(data, requirements);
    const model = state.modelChoice ? {model: state.modelChoice} : {};
    let mustCast = [];
    let precast = [];
    if (data.precast) {
      const factionNeeds = edited.factions || [];
      if (factionNeeds.some(item => item.mode === 'new')) {
        setBusy('正在按需求单生成势力…');
        const factionJob = await post(`/writing/projects/${planTaskProject(job)}/outline-plan/cast/factions/tasks`,
          {requirements: factionNeeds, ...model});
        recordJob(factionJob);
        await waitForJob(factionJob.id);
      }
      const castNeeds = edited.characters || [];
      if (castNeeds.length) {
        setBusy('正在按需求单生成角色…');
        const castJob = await post(`/writing/projects/${planTaskProject(job)}/outline-plan/cast/characters/tasks`, {
          cast_requirements: castNeeds,
          faction_names: factionNeeds.map(item => item.name).filter(Boolean),
          ...model,
        });
        recordJob(castJob);
        const detail = await waitForJob(castJob.id);
        mustCast = detail.result?.must_cast || [];
        precast = detail.result?.characters || [];
      }
    }
    await startPlanTask(`/writing/projects/${planTaskProject(job)}/outline-plan/brief/tasks`, {
      volume_number: result.volume_number || 0,
      target_word_min: result.plan?.target_word_min || 0,
      target_word_max: result.plan?.target_word_max || 0,
      direction: result.direction, skeleton: result.skeleton, requirements: edited,
      must_cast: mustCast, ...model,
    }, '简报生成');
  }, 'primary');
  submit.type = 'button';
  $('task-progress-result').replaceChildren(panel('最终生成结果', stack(
    actions(button('保存草稿', () => void savePlanDraftFromJob(job, result), 'secondary'),
      button('下载结果', () => downloadJobResult(job, result), 'secondary')),
    pager,
    form,
    element('div', {class: 'inline-req-actions'}, submit))));
}

function renderPlanTaskResult(job, result) {
  if (job.kind === 'outline_requirements') {
    renderInlineRequirements(job, result);
    return;
  }
  const isDirection = job.kind === 'outline_directions' || job.kind === 'outline_adopt';
  const candidates = isDirection ? planDirectionCandidates(result) : [];
  if (isDirection) {
    if (planCandidateJobId !== job.id) {
      planCandidateJobId = job.id;
      planCandidateIndex = 0;
    }
    planCandidateIndex = Math.min(planCandidateIndex, Math.max(0, candidates.length - 1));
  }
  const tabs = isDirection && candidates.length
    ? element('div', {class: 'plan-candidate-tabs'}, ...candidates.map((candidate, index) => {
        const headline = String(candidate.headline || `候选 ${index + 1}`);
        const tab = button(headline.length > 14 ? `${headline.slice(0, 14)}…` : headline, () => {
          planCandidateIndex = index;
          renderPlanTaskResult(job, result);
        }, index === planCandidateIndex ? 'primary' : 'secondary');
        tab.title = headline;
        return tab;
      }))
    : null;
  const content = [panel('最终生成结果', stack(
    planToolbar(job, result, candidates),
    tabs,
    element('div', {class: 'plan-result-scroll'}, ...planResultBody(job, result, candidates))))];
  const thinking = String(job?.thinking || '').trim();
  if (thinking) content.push(panel('思考过程', element('pre', {class: 'thinking-text'}, humanizeChapterIds(thinking))));
  $('task-progress-result').replaceChildren(...content);
}

function pagedResultItems(items, renderItem, pageSize = 5) {
  const box = element('div', {class: 'task-result-pages'});
  const pager = element('div', {class: 'task-children-pager'});
  let page = 1;
  const draw = () => {
    const pages = Math.max(1, Math.ceil(items.length / pageSize));
    page = Math.min(Math.max(1, page), pages);
    const start = (page - 1) * pageSize;
    box.replaceChildren(...items.slice(start, start + pageSize).map(renderItem));
    pager.replaceChildren(
      button('上一页', () => { if (page > 1) { page -= 1; draw(); } }, 'secondary', page <= 1),
      element('span', {class: 'muted'}, `第 ${page} / ${pages} 页 · 共 ${items.length} 条`),
      button('下一页', () => { if (page < pages) { page += 1; draw(); } }, 'secondary', page >= pages));
  };
  draw();
  return element('div', {}, box, pager);
}

function templateTaskResultPanel(job, result) {
  if (job.kind === 'world_template_analyze') {
    const template = result.template || {};
    return panel('世界观模板已保存', stack(
      element('div', {class: 'hero-meta'}, template.genre ? pill(template.genre) : null,
        template.source ? pill(template.source) : null),
      element('h3', {}, template.name || job.title || '世界观模板'),
      template.summary ? prose(template.summary) : null,
      template.core_concept ? muted(`核心概念：${template.core_concept}`) : null,
      result.reply ? muted(`模型回复：${result.reply}`) : null,
      actions(button('打开世界观模板库', () => { stopProgress(); openWorldTemplateLibrary(); }, 'primary'))));
  }
  if (job.kind === 'world_template_batch') {
    const items = result.items || [];
    return panel('世界观模板批量分析结果', stack(
      element('div', {class: 'hero-meta'}, pill(`成功 ${result.completed_count ?? 0}`),
        pill(`失败 ${result.failed_count ?? 0}`, (result.failed_count ?? 0) > 0)),
      pagedResultItems(items, item => element('section', {class: 'analysis-technique'},
        element('h3', {}, `第 ${item.index} 条 · ${item.name || '未命名世界'}`),
        item.status === 'completed'
          ? muted(item.summary || `已保存（新增 ${item.created ?? 0}，更新 ${item.updated ?? 0}）`)
          : prose(`失败：${item.message || '分析未完成'}`))),
      ...(result.warnings || []).map(text => muted(text)),
      actions(button('打开世界观模板库', () => { stopProgress(); openWorldTemplateLibrary(); }, 'primary'))));
  }
  if (job.kind === 'faction_template') {
    const template = result.template || {};
    return panel('势力模板已创建并关联', stack(
      element('div', {class: 'hero-meta'}, template.faction_type ? pill(template.faction_type) : null,
        template.alignment ? pill(template.alignment) : null,
        template.behavior ? pill(template.behavior) : null,
        template.source ? pill(template.source) : null),
      element('h3', {}, template.name || job.title || '势力模板'),
      template.summary ? prose(template.summary) : null,
      template.members?.length ? muted(`成员：${template.members.join('、')}`) : null,
      result.reply ? muted(`模型回复：${result.reply}`) : null,
      actions(button('打开势力模板库', () => { stopProgress(); openFactionTemplateLibrary(); }, 'primary'))));
  }
  const character = job.kind.startsWith('character_template');
  const openLibrary = character ? openCharacterTemplateLibrary : openPlotTemplateLibrary;
  const libraryLabel = character ? '打开角色模板库' : '打开剧情模板库';
  const openButton = () => button(libraryLabel, () => { stopProgress(); openLibrary(); }, 'primary');
  if (job.kind === 'character_template_extend') {
    const template = result.template || {};
    return panel('角色模板已扩展并保存', stack(
      element('div', {class: 'hero-meta'},
        template.role_position ? pill(template.role_position) : template.category ? pill(template.category) : null,
        template.lead_candidate ? pill('可作主角') : null,
        template.source ? pill(template.source) : null),
      element('h3', {}, template.name || '角色模板'),
      template.summary ? prose(template.summary) : null,
      template.charm ? muted(`角色魅力：${template.charm}`) : null,
      result.reply ? muted(`模型回复：${result.reply}`) : null,
      actions(openButton())));
  }
  if (job.kind === 'faction_template_batch') {
    const items = result.items || [];
    return panel('势力模板批量分析结果', stack(
      element('div', {class: 'hero-meta'}, pill(`成功 ${result.completed_count ?? 0}`),
        pill(`失败 ${result.failed_count ?? 0}`, (result.failed_count ?? 0) > 0)),
      pagedResultItems(items, item => element('section', {class: 'analysis-technique'},
        element('h3', {}, `第 ${item.index} 条 · ${item.name || '未命名势力'}`),
        item.status === 'completed'
          ? muted(item.summary || `已保存（新增 ${item.created ?? 0}，更新 ${item.updated ?? 0}）`)
          : prose(`失败：${item.message || '分析未完成'}`),
        item.status === 'completed' && item.members?.length
          ? muted(`成员：${item.members.join('、')}`) : null)),
      ...(result.warnings || []).map(text => muted(text)),
      actions(button('打开势力模板库', () => { stopProgress(); openFactionTemplateLibrary(); }, 'primary'))));
  }
  if (job.kind.endsWith('_batch')) {
    const items = result.items || [];
    return panel(character ? '角色模板批量分析结果' : '剧情模板批量分析结果', stack(
      element('div', {class: 'hero-meta'}, pill(`成功 ${result.completed_count ?? 0}`),
        pill(`失败 ${result.failed_count ?? 0}`, (result.failed_count ?? 0) > 0)),
      pagedResultItems(items, item => element('section', {class: 'analysis-technique'},
        element('h3', {}, `第 ${item.index} 条 · ${item.character || item.novel || '未命名'}`),
        item.status === 'completed'
          ? muted(item.summary || `已保存（新增 ${item.created ?? 0}，更新 ${item.updated ?? 0}）`)
          : prose(`失败：${item.message || '分析未完成'}`))),
      ...(result.warnings || []).map(text => muted(text)),
      actions(openButton())));
  }
  const templates = result.templates || [];
  return panel(character ? '角色模板分析结果' : '剧情模板分析结果', stack(
    element('div', {class: 'hero-meta'}, pill(`新增 ${result.created ?? 0} 个`),
      pill(`更新 ${result.updated ?? 0} 个`)),
    result.summary ? prose(result.summary) : null,
    pagedResultItems(templates, item => element('section', {class: 'analysis-technique'},
      element('h3', {}, item.name || '未命名模板'),
      element('div', {class: 'hero-meta'},
        item.role_position ? pill(item.role_position) : item.category ? pill(item.category) : null,
        item.lead_candidate ? pill('可作主角') : null,
        item.template_type ? pill(item.template_type) : null,
        item.source ? pill(item.source) : null),
      item.summary ? prose(item.summary) : null)),
    actions(openButton())));
}

function renderTaskResult(job, result) {
  if (PLAN_TASK_KINDS.includes(job.kind)) {
    consistencyProgress = null;
    renderPlanTaskResult(job, result);
    return;
  }
  consistencyProgress = job.kind === 'consistency' ? {job, result} : null;
  if (job.kind === 'draft') state.reviews.delete(job.resource_id);
  const content = [];
  if (job.kind === 'review') content.push(reviewView(result));
  else if (job.kind === 'reader_panel') {
    content.push(readerSummaryView(result));
    content.push(actions(button('打开读者评审团', () => {
      stopProgress();
      void openProject(job.project_id, {preserveView: true, tab: 'reader'});
    }, 'primary')));
  }
  else if (job.kind === 'chapter_conformance') content.push(chapterConformanceView(result));
  else if (job.kind === 'consistency') {
    content.push(consistencyReportView(result));
    content.push(actions(button('打开审批中心', openApprovals, 'secondary')));
    void loadApprovals();
  }
  else if (job.kind === 'trends' || job.kind === 'topics') content.push(trendReportView(result));
  else if (job.kind === 'setting') content.push(settingExpansionView(result));
  else if (job.kind === 'consistency_stage') {
    const chunks = Array.isArray(result.facts) ? result.facts.length : 0;
    const issues = Array.isArray(result.issues) ? result.issues.length : 0;
    content.push(panel('一致性阶段完成', stack(
      prose(result.summary || `已处理 ${chunks} 条结构化事实，保留 ${issues} 条候选问题。`),
      element('div', {class: 'hero-meta'}, pill(`事实 ${chunks}`), pill(`候选 ${issues}`, issues > 0)))));
  }
  else if (job.kind === 'humanize') {
    const before = (result && result.tells_before) || {};
    const after = (result && result.tells_after) || {};
    content.push(panel('减弱 AI 痕迹', stack(
      element('div', {class: 'hero-meta'}, pill(`改写前 ${before.total ?? 0} 处`),
        pill(`改写后 ${after.total ?? 0} 处`), pill(`每千字 ${before.per_1000 ?? 0} → ${after.per_1000 ?? 0}`)),
      result?.warning ? prose(result.warning) : null,
      ...(result?.changes || []).map(row => element('section', {class: 'analysis-technique'},
        element('div', {class: 'hero-meta'}, pill(row.kind)),
        element('blockquote', {class: 'prose consistency-quote'}, row.before),
        prose(row.after), row.reason ? muted(row.reason) : null)),
      result?.summary ? muted(result.summary) : null)));
  }
  else if (job.kind === 'humanize_batch') {
    const rows = result?.chapters || [];
    content.push(panel('AI 消痕结果', stack(
      element('div', {class: 'hero-meta'}, pill(`成功 ${result?.fixed_count ?? rows.length} 章`),
        pill(`失败 ${result?.failed_count ?? 0}`, (result?.failed_count ?? 0) > 0)),
      pagedResultItems(rows, row => element('section', {class: 'analysis-technique'},
        element('h3', {}, `第 ${row.chapter_number ?? row.chapter_id} 章`),
        element('div', {class: 'hero-meta'}, pill(`${row.total_before} → ${row.total_after} 处`),
          pill(`每千字 ${row.per_1000_before} → ${row.per_1000_after}`),
          pill(`改动 ${row.changes} 处`)))),
      ...(result?.warnings || []).map(text => muted(text)))));
  }
  else if (job.kind === 'health_fix') {
    content.push(panel('体检修复结果', stack(
      element('div', {class: 'hero-meta'}, pill(`修复 ${result?.fixed_count ?? 0} 章`),
        pill(`失败 ${result?.failed_count ?? 0}`, (result?.failed_count ?? 0) > 0)),
      pagedResultItems(result?.chapters || [], row => element('section', {class: 'analysis-technique'},
        element('h3', {}, `第 ${row.chapter_number} 章 ${row.title || ''}`),
        ...(row.notes || []).map(note => prose(`· ${note}`)))),
      ...(result?.warnings || []).map(text => muted(text)))));
  }
  else if (job.kind === 'plan_chapter') {
    const entry = (result && result.entry) || {};
    content.push(panel('本章规划', stack(
      prose(entry.title ? `${entry.title}` : (result?.warning || '本章规划已保存')),
      entry.summary ? prose(entry.summary) : null,
      element('div', {class: 'hero-meta'}, pill(`关联伏笔 ${result?.linked || 0}`)))));
  }
  else if (job.kind === 'draft_chapter') {
    content.push(panel('本章正文', stack(
      prose(`本章正文已保存 ${Number(result?.word_count || 0).toLocaleString()} 字。`),
      element('div', {class: 'hero-meta'}, pill(`人物进展 ${result?.progress_count || 0} 条`),
        result?.warning ? muted(result.warning) : null))));
  }
  else if (job.kind === 'world_template') {
    const template = result.template || {};
    content.push(panel('AI 世界观拆解结果', stack(
      prose('已按语义把整段文本拆解为结构化模板，可核对后直接用于新建小说。'),
      worldTemplateView({template}))));
    content.push(actions(button('用此模板新建小说', () => {
      stopProgress();
      openWorldTemplateDialog(template);
    }, 'primary')));
  }
  else if (job.kind === 'worldbuilding' && result.version_no) {
    content.push(panel('世界观已保存', stack(
      prose(`已生成世界观 v${result.version_no}：${result.title || ''}`),
      result.summary ? prose(result.summary) : null,
      muted('世界观已更新。如果第一卷大纲基于旧世界观生成，建议重写第一卷大纲，或重新规划后续卷。'),
      actions(
        button('打开作品概览', () => {
          stopProgress();
          void openProject(job.project_id, {preserveView: true, tab: 'overview'});
        }, 'primary'),
        button('去重写大纲', () => {
          stopProgress();
          void openProject(job.project_id, {preserveView: true, tab: 'outline'});
        }, 'secondary')))));
  }
  else if (job.kind === 'characters' && result.character_id) {
    content.push(panel('角色档案已保存', stack(
      prose(`已按补充要求重新生成：${result.name || '角色'}`),
      actions(button('打开角色档案', () => {
        stopProgress();
        void openProject(job.project_id, {preserveView: true, tab: 'characters'});
      }, 'primary')))));
  }
  else if (templateTaskKinds.includes(job.kind)) {
    content.push(templateTaskResultPanel(job, result));
  }
  else {
    let message = '生成结果已保存，可打开小说查看。';
    if (job.kind === 'worldbuilding') message = result.persistence?.error ? `生成完成但保存未完整：${result.persistence.error}` :
      result.persistence?.character_ids?.length >= 2 ?
        '世界观、势力与男女主已保存。下一步：到创作工作台生成大纲。' : '生成已完成，请核对项目与角色的保存状态。';
    if (job.kind === 'outline') {
      message = `大纲 v${result.version_no} 已保存，共 ${result.volume_ids.length} 卷。`;
      if (result.brief_check?.failed) message += ' 有未满足规划简报的项，见下方对照。';
      else if (result.brief_check) message += ' 规划简报全部命中。';
    }
    if (job.kind === 'plan') {
      message = result.chapters.length ? `已保存 ${result.chapters.length} 个计划章节。` : '本次没有新增章节。';
      if (result.failed_count) {
        message += ` 有 ${result.failed_count} 章未通过校验已跳过：${(result.warnings || []).join('；')}。可再次规划补齐。`;
      } else if (result.warnings?.length) {
        message += ` ${result.warnings.join('；')}`;
      }
    }
    if (job.kind === 'draft') {
      message = job.title?.startsWith('润色') ? `正文已润色并保存，共 ${result.word_count} 字。` :
        job.title?.startsWith('续写') ? `续写内容已追加，正文共 ${result.word_count} 字。` :
          `正文已保存，共 ${result.word_count} 字；人物正文进展可另行分析。`;
        if (result.warning) message += ` ${result.warning}`;
    }
    if (job.kind === 'consistency_repair') {
      for (const row of result.chapters) state.reviews.delete(row.chapter_id);
      message = `已按采纳的修复意见保存 ${result.completed_count} 章正文：${result.chapters.map(row => `第 ${row.chapter_number} 章 · ${row.title}`).join('、')}。人物正文进展可重新分析，修复结果可再次核对。`;
      if (result.failed_count) message += `另有 ${result.failed_count} 条问题未能修复，可在核对报告中查看状态并重试。`;
    }
    if (job.kind === 'batch_draft') {
      message = `已按顺序保存 ${result.completed_count} 章正文。`;
      if (result.failed_count) message += ` 有 ${result.failed_count} 章生成失败已跳过：${result.warning || ''}`;
      else if (result.warning) message += '部分章节的人物进展未保存，详见下方提示。';
      else message += '全部正文生成后已逐章分析人物进展。';
    }
    if (job.kind === 'character_progress') {
      message = `已分析并保存本章 ${result.updated_count} 位角色的人物正文进展。`;
      if (result.skipped_count) message += `另有 ${result.skipped_count} 位角色因原文依据不足未保存。`;
    }
    if (job.kind === 'characters') {
      const counts = [['protagonist', '主角'], ['important', '重要配角'], ['supporting', '配角']]
        .filter(([kind]) => result.counts[kind]).map(([kind, label]) => `${label} ${result.counts[kind]} 位`).join('、');
      message = !result.character_ids.length && result.profile_character_ids?.length ?
        `已保存 ${result.profile_character_ids.length} 位角色的阶段档案。` :
        `已新增 ${result.character_ids.length} 位角色${counts ? `（${counts}）` : ''}${result.reused_character_ids?.length ? `，复用 ${result.reused_character_ids.length} 位配角并保存本卷新戏份` : ''}${result.profile_character_ids?.length ? '，阶段档案已一并保存' : ''}。`;
    }
    content.push(panel('生成结果', prose(message)));
    if (job.kind === 'outline' && result.brief_check) content.push(briefCheckPanel(result.brief_check));
  }
  if (result.warning || result.persistence?.error) content.push(prose(result.warning || result.persistence.error));
  const projectId = job.project_id || result.project_id || result.persistence?.project_id;
  if (job.kind === 'consistency_stage') {
    content.push(muted('这是父任务的分阶段子任务，不单独生成最终报告；请返回父任务查看汇总结果。'));
  } else if (projectId) {
    content.push(actions(button('打开小说查看结果', async () => {
    const requestingAccount = account;
    stopProgress();
    state.screen = 'project';
    await loadLibrary(projectId);
    if (account !== requestingAccount || state.project?.id !== projectId) return;
    if (job.kind === 'consistency') {
      // 一致性核对已改为正文保存后自动发起，结果统一并入全书体检；不再恢复到手动选章页面。
      state.tab = 'health';
      state.consistencyReport = result;
      state.healthReport = null;
      state.entityReviews = null;
      await activate('health');
      void loadEntityReviews(projectId);
    } else if (job.kind === 'characters') {
      if (result.volume_id) {
        state.tab = 'outline';
        await loadOutline(result.outline_id || job.resource_id, result.volume_id);
      } else {
        state.tab = 'characters';
        if (result.outline_id) state.characterOutlineId = result.outline_id;
        await loadCharacters();
      }
    } else if (job.kind === 'style_baseline') {
      state.tab = 'chapters';
      try { state.project = await api(`/projects/${job.project_id || job.resource_id}`, {}); }
      catch (error) { /* 读取失败时保留旧基准，不影响其它操作 */ }
    } else if (job.kind === 'character_progress') {
      state.tab = 'characters';
      await loadCharacters();
    } else if (job.kind === 'outline') {
      state.tab = 'outline';
      state.volumeIndex = null;
      await loadOutline(result.outline_id);
    } else if (['plan', 'draft', 'batch_draft', 'review', 'consistency_repair', 'chapter_summary'].includes(job.kind)) {
      state.tab = 'chapters';
      if (job.kind === 'review') state.reviews.set(job.resource_id, result);
      await loadChapters(0, result.chapters?.[0]?.chapter_id || job.resource_id);
    }
    render();
  }, 'primary')));
  }
  // 结构化任务正文不展示，但思考过程值得回看：有就折叠展示，没有就说明原因并给重试入口。
  const thinkingText = String(job?.thinking || '').trim();
  if (thinkingText) {
    content.push(panel('思考过程', element('pre', {class: 'thinking-text'}, humanizeChapterIds(thinkingText)),
      '模型返回的推理内容，只用于核对思路，不参与保存。'));
  } else if (job?.status === 'completed' || job?.status === 'failed') {
    const supportsThinking = modelSupportsThinking(state.lastTask?.payload?.model);
    content.push(muted(supportsThinking
      ? '本次没有收到思考内容：可能是左侧「深度思考」开关关闭，或当前模型不返回推理内容。'
      : '当前模型不支持深度思考，因此没有返回思考内容。'));
    if (supportsThinking && state.lastTask) {
      content.push(actions(button('开启深度思考并重试', retryLastTaskWithThinking, 'secondary')));
    }
  }
  content.push(actions(button('下载结果', () => downloadJobResult(job, result), 'secondary')));
  $('task-progress-result').replaceChildren(
    element('h2', {class: 'result-title'}, '最终生成结果'), ...content);
}

async function retryLastTaskWithThinking() {
  if (!state.lastTask) return;
  if (!modelSupportsThinking(state.lastTask.payload?.model)) {
    notify('当前模型不支持深度思考，无法带思考重试。', 'error');
    return;
  }
  state.thinking = true;
  try { localStorage.setItem(thinkingStorageKey, 'on'); } catch { /* Storage is optional. */ }
  const toggle = $('thinking-toggle');
  if (toggle) toggle.checked = true;
  setBusy('正在带深度思考重试…');
  try {
    const job = await post(state.lastTask.path, {...state.lastTask.payload, thinking: true});
    recordJob(job);
    notify('已重新提交：这次会请求模型输出思考过程。');
    void openProgress(job.id);
  } catch (error) {
    notify(`重试失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

async function loadTaskChildren(parentId) {
  const requestingAccount = account;
  if (!parentId || progressId !== parentId) return;
  try {
    const data = await api(`/generation-jobs/${parentId}/children`);
    if (progressId !== parentId || account !== requestingAccount) return;
    renderTaskChildren(data.plan || [], data.items || []);
  } catch {
    // The parent page remains usable if the child list endpoint is unavailable.
  }
}

function renderTaskChildren(plan, items) {
  const box = $('task-children');
  const list = $('task-children-list');
  const byId = new Map(items.map(item => [item.id, item]));
  const entries = plan.length ? plan : items.map(item => ({
    id: item.id, title: item.title, stage_label: '', status: item.status,
    job_id: item.id, kind: item.kind,
  }));
  if (!entries.length) {
    box.hidden = true;
    list.replaceChildren();
    return;
  }
  box.hidden = false;
  const statusOf = entry => (entry.job_id && byId.get(entry.job_id)?.status) || entry.status || 'pending';
  const completed = entries.filter(entry => statusOf(entry) === 'completed').length;
  const overallStatus = completed === entries.length ? 'completed'
    : entries.some(entry => statusOf(entry) === 'failed') ? 'failed' : 'running';
  const overall = element('div', {class: `task-child-row task-child-overall ${overallStatus}`},
    element('div', {class: 'task-child-info'}, element('strong', {}, '总进度'),
      element('span', {class: 'task-child-meta'}, `已完成 ${completed}/${entries.length} 个阶段`)));
  const pageCount = Math.max(1, Math.ceil(entries.length / TASK_CHILDREN_PAGE_SIZE));
  taskChildrenPage = Math.min(Math.max(1, taskChildrenPage), pageCount);
  const start = (taskChildrenPage - 1) * TASK_CHILDREN_PAGE_SIZE;
  const pageEntries = entries.slice(start, start + TASK_CHILDREN_PAGE_SIZE);
  let lastStage = '';
  const rows = pageEntries.map(entry => {
    const child = entry.job_id ? byId.get(entry.job_id) : null;
    const status = child?.status || entry.status || 'pending';
    const stage = entry.stage_label || '';
    const stageHeading = stage && stage !== lastStage ? element('div', {class: 'task-stage-heading'}, stage) : null;
    lastStage = stage || lastStage;
    const targetJob = entry.job_id || (entry.kind === 'parent' ? progressId : null);
    const message = child?.message || (status === 'pending' ? '等待前一阶段完成' :
      status === 'completed' ? '阶段已完成' : '正在执行');
    const open = () => targetJob ? openChildTask(targetJob) : notify('该阶段尚未开始。', 'error');
    const row = element('div', {class: `task-child-row ${status}`, role: 'button',
      tabindex: targetJob ? '0' : null, title: '点击查看任务详情', click: open},
      element('div', {class: 'task-child-info'},
        element('strong', {}, entry.title || '子任务'),
        element('span', {class: 'task-child-meta'}, message)));
    if (targetJob) row.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        open();
      }
    });
    return stack(stageHeading, row);
  });
  const pager = pageCount > 1 ? element('div', {class: 'task-children-pager'},
    button('上一页', () => {
      if (taskChildrenPage > 1) {
        taskChildrenPage -= 1;
        renderTaskChildren(plan, items);
      }
    }, 'secondary', taskChildrenPage <= 1),
    element('span', {class: 'muted'}, `第 ${taskChildrenPage}/${pageCount} 页 · 共 ${entries.length} 条`),
    button('下一页', () => {
      if (taskChildrenPage < pageCount) {
        taskChildrenPage += 1;
        renderTaskChildren(plan, items);
      }
    }, 'secondary', taskChildrenPage >= pageCount)) : null;
  list.replaceChildren(overall, ...rows, ...(pager ? [pager] : []));
}

async function loadChildTask(id, token) {
  const detail = await api(`/generation-jobs/${id}`);
  if (childTaskId !== id || childTaskToken !== token) return;
  $('task-child-eyebrow').textContent = detail.kind === 'consistency_stage' ? '一致性子任务' : '任务实时内容';
  $('task-child-title').textContent = detail.title || '任务';
  $('task-child-status').textContent = `${jobStatuses[detail.status] || '进行中'} · ${detail.message || ''}`;
  const thinking = detail.thinking || '';
  $('task-child-thinking-wrap').hidden = !thinking;
  $('task-child-thinking').textContent = thinking;
  let content = detail.text || '';
  if (!content && detail.error?.message) content = `错误：${detail.error.message}`;
  if (!content && detail.result) content = JSON.stringify(detail.result, null, 2);
  $('task-child-content').textContent = content || '等待模型返回内容…';
  $('task-child-content').scrollTop = $('task-child-content').scrollHeight;
  if (['completed', 'failed'].includes(detail.status) && childTaskTimer) {
    clearInterval(childTaskTimer);
    childTaskTimer = null;
  }
}

async function openChildTask(id) {
  childTaskId = id;
  const token = {};
  childTaskToken = token;
  if (childTaskTimer) clearInterval(childTaskTimer);
  childTaskTimer = null;
  $('task-child-title').textContent = '任务';
  $('task-child-eyebrow').textContent = '任务实时内容';
  $('task-child-status').textContent = '正在连接任务…';
  $('task-child-content').textContent = '等待模型返回内容…';
  $('task-child-thinking').textContent = '';
  $('task-child-thinking-wrap').hidden = true;
  $('task-child-dialog').showModal();
  try {
    await loadChildTask(id, token);
    if (childTaskId === id && childTaskToken === token && !['completed', 'failed'].includes(
      (await api(`/generation-jobs/${id}`)).status)) {
      childTaskTimer = setInterval(() => {
        void loadChildTask(id, token).catch(() => {});
      }, 800);
    }
  } catch (error) {
    $('task-child-status').textContent = `子任务读取失败：${error.message}`;
  }
}

let progressBookCache = null;

function setProgressStatus(label, failed = false) {
  const node = $('task-progress-status');
  if (!node) return;
  node.textContent = ` · ${label}`;
  node.style.color = failed ? 'var(--rust)' : '';
}

async function applyProgressTitle(job) {
  const projectId = job?.project_id || job?.resource_id;
  let book = state.project?.id === projectId ? state.project.title : '';
  if (!book && projectId) {
    if (progressBookCache?.id === projectId) {
      book = progressBookCache.title;
    } else {
      try {
        const project = await api(`/projects/${projectId}`);
        progressBookCache = {id: projectId, title: project.title || ''};
        book = project.title || '';
      } catch (error) {
        book = '';
      }
    }
  }
  const title = job?.title || '任务';
  $('task-progress-title').textContent = book ? `《${book}》：${title}` : title;
}

async function openProgress(id) {
  notify();
  stopProgress();
  const controller = new AbortController();
  progressAbort = controller;
  progressId = id;
  const requestingAccount = account;
  state.screen = 'progress';
  taskChildrenPage = 1;
  document.body.classList.add('task-progress-open');
  let job = jobList.find(item => item.id === id) || {id};
  $('task-progress-title').textContent = job.title || '正在打开任务…';
  setProgressStatus('连接中');
  void applyProgressTitle(job);
  void ensureProgressChapterMap(job.project_id || job.resource_id);
  renderTaskFlow(job);
  $('task-flow-detail').hidden = false;
  $('task-flow-toggle').textContent = '收起';
  $('task-flow-toggle').setAttribute('aria-expanded', 'true');
  $('task-progress-result').replaceChildren();
  $('task-children').hidden = true;
  $('task-children-list').replaceChildren();
  $('reconnect-progress').hidden = true;
  render();
  progressGeneration.begin();
  if (BATCH_STREAM_HIDDEN_KINDS.includes(job.kind)) progressGeneration.hide();
  void loadTaskChildren(id);
  taskChildrenTimer = setInterval(() => void loadTaskChildren(id), 1200);
  try {
    const result = await watchGeneration(`${API_BASE_URL}/generation-jobs/${id}/events`, (event, data) => {
      if (progressId !== id || progressAbort !== controller || account !== requestingAccount) return;
      if (event === 'snapshot') {
        job = data;
        if (BATCH_STREAM_HIDDEN_KINDS.includes(data.kind)) progressGeneration.hide();
        $('task-progress-title').textContent = data.title;
        setProgressStatus(jobStatuses[data.status] || '进行中', data.status === 'failed');
        void applyProgressTitle(data);
        void ensureProgressChapterMap(data.project_id || data.resource_id);
        renderTaskFlow(data);
      }
      progressGeneration.event(event, data);
    }, {signal: controller.signal});
    if (progressAbort !== controller || account !== requestingAccount) return;
    progressGeneration.finish(result.warning || '生成完成');
    // 非流式返回（或模型没有输出分片）时不留一个空的“等待模型返回内容”框。
    if (progressGeneration.isEmpty()) progressGeneration.hide();
    setProgressStatus('已完成');
    void applyProgressTitle(job);
    if (taskChildrenTimer) clearInterval(taskChildrenTimer);
    taskChildrenTimer = null;
    void loadTaskChildren(id);
    // 补拉详情：思考内容只存在任务详情里，列表里没有。
    let detail = null;
    try { detail = await api(`/generation-jobs/${id}`); } catch { /* 拉不到就用流里的信息 */ }
    const finished = {...job, status: (detail && detail.status) || job.status || 'completed',
      thinking: (detail && detail.thinking) || job.thinking || ''};
    setProgressStatus(jobStatuses[finished.status] || '已完成', finished.status === 'failed');
    void applyProgressTitle(finished);
    renderTaskFlow(finished);
    if (finished.kind === 'outline' && state.planOutlineJob === finished.id
        && outlinePlanDraft?.projectId === planTaskProject(finished)) {
      const volume = outlinePlanDraft.volumeNumber;
      outlinePlanDraft = null;
      state.planOutlineJob = null;
      void api(`/writing/projects/${planTaskProject(finished)}/outline-plan/draft`,
        {method: 'DELETE', filters: {volume_number: volume}}).catch(() => {});
    }
    renderTaskResult(finished, result);
    void loadJobs();
  } catch (error) {
    if (controller.signal.aborted || progressAbort !== controller || account !== requestingAccount) return;
    let detail = null;
    try { detail = await api(`/generation-jobs/${id}`); } catch { /* 读不到详情时按连接中断处理 */ }
    const terminal = Boolean(detail && ['completed', 'failed'].includes(detail.status));
    const finished = {...job, ...(detail || {})};
    progressGeneration.fail(error.message);
    setProgressStatus(terminal && finished.status === 'failed' ? '未完成' : '连接中断', true);
    $('task-progress-result').replaceChildren(failureRecoveryView(finished, error.message));
    openTaskResultDialog();
    // 已结束的任务重连只会再次失败；只有连接中断/服务临时不可用才给重连入口。
    $('reconnect-progress').hidden = terminal;
    if (taskChildrenTimer) clearInterval(taskChildrenTimer);
    taskChildrenTimer = null;
    void loadTaskChildren(id);
    void loadJobs();
    setBusy();
  }
}

function failureRecoveryView(job, message) {
  const actionsList = [];
  const stale = /依据已变化|正文发生变化|缺少正文快照/.test(message || "");
  const retryable = PLAN_TASK_KINDS.includes(job.kind) || ['cast_factions', 'cast_characters'].includes(job.kind);
  if (retryable) {
    actionsList.push(button('重试本步骤', () => retryPlanTask(job), 'primary'));
  }
  if (job.kind === "worldbuilding") {
    actionsList.push(button("恢复填写并重试", () => resumeWorldbuilding(job.id), "primary"));
  }
  if (job.kind === "consistency_repair" && stale && lastRepairRequest) {
    actionsList.push(button("按当前正文强制修复", forceRepairLast, "primary"));
  }
  const hint = retryable
    ? "可先在左侧切换模型，再点「重试本步骤」；失败步骤的结果仍可保存草稿或下载。"
    : job.kind === "worldbuilding"
      ? "失败任务的原始填写已保存，恢复后会重新打开世界观表单，不会自动覆盖已有项目。"
      : job.kind === "consistency_repair"
        ? "修复被拒绝是因为核对之后正文或设定被改过：可以按当前正文强制修复（完成后请复核），或重新核对再修。"
        : "失败任务的原始填写已保存，可返回任务列表或调整后重试。";
  return panel("任务未完成", stack(muted(message || "生成过程异常，请核对保存结果后重试。"), muted(hint),
    actions(...actionsList)));
}

async function retryPlanTask(job) {
  try {
    const detail = await api(`/generation-jobs/${job.id}`);
    const path = planRetryPath(job);
    if (!path) return;
    if (!detail.request || !Object.keys(detail.request).length) {
      notify('这条旧任务没有保存请求参数，请返回大纲页重新开始规划。', 'error');
      return;
    }
    const payload = {...detail.request, ...(state.modelChoice ? {model: state.modelChoice} : {})};
    await startPlanTask(path, payload, '重试规划步骤');
  } catch (error) {
    notify(`重试失败：${error.message}`, 'error');
  }
}

async function forceRepairLast() {
  if (!lastRepairRequest) return;
  setBusy("正在按当前正文重新提交修复…");
  try {
    const job = await post(lastRepairRequest.url, {...lastRepairRequest.body, allow_stale: true});
    recordJob(job);
    notify("已按当前正文重新提交修复；完成后请复核改动，必要时再核对一次。");
    void openProgress(job.id);
  } catch (error) {
    notify(`提交失败：${error.message}`, "error");
  } finally {
    setBusy();
  }
}

async function resumeWorldbuilding(jobId) {
  try {
    const detail = await api(`/generation-jobs/${jobId}`);
    const saved = detail.request || {};
    if (!saved.world_template && !saved.project_id) {
      notify('该任务没有可恢复的填写。', 'error');
      return;
    }
    stopProgress();
    if (saved.model) {
      state.modelChoice = saved.model;
      syncModelPicker();
    }
    if (saved.world_template) {
      openWorldTemplateDialog(saved.world_template);
      $('novel-title').value = saved.title || '';
    } else {
      if (state.project?.id !== saved.project_id) {
        await openProject(saved.project_id, {preserveView: true, tab: 'overview'});
      }
      worldGenerateDialog(state.worlds?.[0] || null, saved.instruction || '');
      return;
    }
    notify('已恢复上次填写，请核对后重新生成。');
  } catch (error) {
    notify(`恢复填写失败：${error.message}`, 'error');
  }
}

// 任务中心筛选浮层：点浮层外面或按 Esc 收起。
document.addEventListener('click', event => {
  if (!state.openTaskFilter) return;
  if (event.target instanceof Element && event.target.closest('.task-filter-dropdown')) return;
  state.openTaskFilter = null;
  if (state.screen === 'tasks') render();
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || !state.openTaskFilter) return;
  state.openTaskFilter = null;
  if (state.screen === 'tasks') render();
});

$('generation-tasks').onclick = () => openTasks('all');
$('approval-center').onclick = openApprovals;
$('back-to-tasks').onclick = () => openTasks();
$('reconnect-progress').onclick = () => { if (progressId) void openProgress(progressId); };

async function allRows(path, filters = {}) {
  const items = [];
  let page;
  do {
    page = await api(path, {filters: {...filters, limit: 100, offset: items.length}});
    items.push(...page.items);
  } while (page.has_more && page.items.length);
  return items;
}

function notify(text = '', kind = '', duration = 3000) {
  if (text && kind === 'error') duration = 3000;
  const node = $('notice');
  if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = null; }
  node.hidden = !text;
  node.textContent = text;
  node.dataset.kind = kind;
  node.classList.toggle('toast', Boolean(text && duration));
  if (text && duration) {
    noticeTimer = setTimeout(() => {
      node.hidden = true;
      node.classList.remove('toast');
      noticeTimer = null;
    }, duration);
  }
}

function setBusy(message = '') {
  state.busy = Boolean(message);
  $('activity').hidden = !message;
  $('activity-text').textContent = message;
  $('new-project').disabled = state.busy;
  $('refresh').disabled = state.busy;
  $('open-trash').disabled = state.busy;
  $('account-logout').disabled = state.busy;
  $('account-password-change').disabled = state.busy;
  renderLibrary();
}

function connection(message, status) {
  $('connection').textContent = message;
  $('connection').dataset.state = status;
}

function renderLibrary() {
  $('library-title').textContent = account?.is_admin ? '全部账号的小说' : '项目书架';
  $('library-owner-control').hidden = !account?.is_admin;
  const owners = new Map(state.projects.map(project => [String(project.account_id ?? 'unassigned'), projectOwner(project)]));
  $('library-owner').replaceChildren(element('option', {value: 'all'}, '全部账号'),
    ...[...owners].map(([id, name]) => element('option', {value: id}, name)));
  if (state.libraryOwner !== 'all' && !owners.has(state.libraryOwner)) state.libraryOwner = 'all';
  $('library-owner').value = state.libraryOwner;
  const projects = state.projects.filter(project => !account?.is_admin || state.libraryOwner === 'all' ||
    String(project.account_id ?? 'unassigned') === state.libraryOwner);
  const projectButton = project => {
    const name = project.title || '未命名小说';
    const subtitle = `${account?.is_admin ? `${project.genre || '小说'} · ${projectOwner(project)}` : project.genre || '小说'}${project.is_public ? ' · 已公开' : ''}`;
    // The rail truncates long titles; the tooltip always shows the whole entry.
    return element('button',
      {type: 'button', class: 'project-link', title: `${name} · ${subtitle}`,
        'aria-current': String(state.project?.id === project.id),
        disabled: state.busy, click: () => openProject(project.id)},
      element('span', {class: 'project-badge', 'aria-hidden': 'true'}, Array.from(name)[0]),
      element('span', {}, element('strong', {}, name), element('small', {}, subtitle)));
  };
  if (!projects.length) {
    $('projects').replaceChildren(element('p', {class: 'rail-note'},
      state.libraryError ? '书架读取失败，点击刷新重试。' : '还没有小说项目。'));
    return;
  }
  if (!account?.is_admin) {
    $('projects').replaceChildren(...projects.map(projectButton));
    return;
  }
  const ownProjects = projects.filter(project => String(project.account_id) === String(account.id));
  const otherProjects = projects.filter(project => String(project.account_id) !== String(account.id));
  const projectGroup = (title, rows, emptyText) => element('section', {class: 'project-group'},
    element('h3', {class: 'project-group-title'}, title),
    rows.length ? rows.map(projectButton) : element('p', {class: 'rail-note'}, emptyText));
  $('projects').replaceChildren(
    projectGroup('我的小说', ownProjects, '暂无自己的小说。'),
    projectGroup('其他账号小说', otherProjects, '暂无其他账号小说。'));
}

$('library-owner').onchange = event => { state.libraryOwner = event.target.value; renderLibrary(); };

async function loadTrash() {
  const token = key('trash');
  state.trashLoading = true;
  state.trashError = null;
  render();
  try {
    const items = await api('/projects/trash');
    if (current('trash', token)) {
      state.trash = items;
      const ids = new Set(items.map(item => String(item.id)));
      if (!(state.trashSelection instanceof Set)) state.trashSelection = new Set();
      for (const id of [...state.trashSelection]) {
        if (!ids.has(String(id))) state.trashSelection.delete(id);
      }
    }
  } catch (error) {
    if (current('trash', token)) state.trashError = error.message;
  } finally {
    if (current('trash', token)) { state.trashLoading = false; render(); }
  }
}

function openTrash() {
  stopProgress();
  state.screen = 'trash';
  state.trash = null;
  state.trashPage = 1;
  state.trashSelection = new Set();
  void loadTrash();
  render();
}

async function moveProjectToTrash() {
  const project = state.project;
  if (!project || readOnlyProject() || state.busy) return;
  if (!window.confirm(`确定将《${project.title || '未命名小说'}》移入回收站吗？七天后将自动彻底删除。`)) return;
  const requestingAccount = account;
  setBusy('正在移入回收站…');
  try {
    await api(`/projects/${project.id}`, {method: 'DELETE'});
    if (account !== requestingAccount) return;
    notify('小说已移入回收站，七天后会自动清理。');
    await loadLibrary();
  } catch (error) {
    if (account === requestingAccount) notify(`移入回收站失败：${error.message}`, 'error');
  } finally {
    if (account === requestingAccount) { setBusy(); render(); }
  }
}

async function restoreTrashProject(project) {
  if (state.busy) return;
  const requestingAccount = account;
  setBusy('正在恢复小说…');
  try {
    await api(`/projects/${project.id}/restore`, {method: 'POST'});
    if (account !== requestingAccount) return;
    notify(`《${project.title || '未命名小说'}》已恢复。`);
    await Promise.all([loadTrash(), loadLibrary(project.id, {preserveScreen: false})]);
  } catch (error) {
    if (account === requestingAccount) notify(`恢复失败：${error.message}`, 'error');
  } finally {
    if (account === requestingAccount) { setBusy(); render(); }
  }
}

async function purgeTrashProjects(projects, all = false) {
  if (state.busy || !projects.length) return;
  const label = all
    ? `回收站中全部 ${projects.length} 本小说`
    : `选中的 ${projects.length} 本小说`;
  if (!window.confirm(`确定立即彻底删除${label}吗？所有世界观、大纲、角色、章节和档案都将删除且无法恢复。`)) return;
  const requestingAccount = account;
  setBusy('正在彻底删除小说及关联数据…');
  let deleted = 0;
  let failed = 0;
  try {
    const queue = [...projects];
    while (queue.length) {
      const batch = queue.splice(0, 6);
      const results = await Promise.allSettled(batch.map(async project => {
        await api(`/projects/${project.id}/purge`, {method: 'DELETE'});
        return project.id;
      }));
      for (const result of results) {
        if (result.status === 'fulfilled') {
          deleted += 1;
          state.trashSelection.delete(String(result.value));
        } else {
          failed += 1;
        }
      }
    }
    if (account !== requestingAccount) return;
    notify(failed
      ? `已彻底删除 ${deleted} 本，${failed} 本删除失败。`
      : `已彻底删除 ${deleted} 本小说。`, failed ? 'error' : '');
    await loadTrash();
    await loadLibrary();
  } catch (error) {
    if (account === requestingAccount) notify(`彻底删除失败：${error.message}`, 'error');
  } finally {
    if (account === requestingAccount) { setBusy(); render(); }
  }
}

async function purgeTrashProject(project) {
  await purgeTrashProjects([project]);
}

function trashView() {
  if (state.trashError) return panel('回收站', stack(prose(`读取失败：${state.trashError}`), button('重试', loadTrash, 'secondary')),
    '删除超过七天的小说会由后台自动清理。');
  if (state.trashLoading || !state.trash) return empty('正在读取回收站', '请稍候。');
  const items = state.trash;
  if (!items.length) return panel('回收站', stack(muted('回收站为空。')),
    '小说删除后可在这里恢复。', button('刷新回收站', loadTrash, 'secondary', state.busy));
  const pageSize = 4;
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
  const pageNo = Math.min(Math.max(1, Number(state.trashPage) || 1), totalPages);
  state.trashPage = pageNo;
  const pageItems = items.slice((pageNo - 1) * pageSize, pageNo * pageSize);
  if (!(state.trashSelection instanceof Set)) state.trashSelection = new Set();
  const selected = state.trashSelection;
  const selectAll = element('input', {type: 'checkbox'});
  const chosenOnPage = pageItems.filter(item => selected.has(String(item.id))).length;
  selectAll.checked = Boolean(pageItems.length) && chosenOnPage === pageItems.length;
  selectAll.indeterminate = chosenOnPage > 0 && chosenOnPage < pageItems.length;
  selectAll.disabled = state.busy || !pageItems.length;
  selectAll.addEventListener('change', () => {
    for (const item of pageItems) {
      if (selectAll.checked) selected.add(String(item.id));
      else selected.delete(String(item.id));
    }
    render();
  });
  const selectedProjects = items.filter(item => selected.has(String(item.id)));
  const toolbar = element('div', {class: 'trash-toolbar'},
    element('label', {class: 'trash-select-all'}, selectAll, '全选当前'),
    element('span', {class: 'muted'}, `已选 ${selectedProjects.length} 个`),
    actions(
      button('批量删除', () => void purgeTrashProjects(selectedProjects), 'danger', state.busy || !selectedProjects.length),
      button('全部删除', () => void purgeTrashProjects(items, true), 'danger', state.busy)));
  return panel('回收站', stack(
    muted('移入回收站的小说会保留七天，之后自动彻底删除。你也可以立即恢复或永久删除。'),
    toolbar,
    localPaging(pageNo, totalPages, page => { state.trashPage = page; render(); }),
    ...pageItems.map(project => {
      const id = String(project.id);
      const box = element('input', {type: 'checkbox', checked: selected.has(id),
        'aria-label': `选择小说：${project.title || '未命名小说'}`});
      box.addEventListener('change', () => {
        if (box.checked) selected.add(id);
        else selected.delete(id);
        render();
      });
      return element('article', {class: 'trash-row'},
      element('label', {class: 'trash-select'}, box,
        element('span', {}, element('strong', {}, project.title || '未命名小说'),
          muted(`${project.genre || '小说'} · 将于 ${new Date(project.purge_at).toLocaleString()} 自动清理`))),
      actions(button('恢复小说', () => restoreTrashProject(project), 'secondary', state.busy),
        button('立即彻底删除', () => purgeTrashProject(project), 'danger', state.busy)));
    })
  ), '小说删除后可在这里恢复。', button('刷新回收站', loadTrash, 'secondary', state.busy));
}

function openTrends() {
  stopProgress();
  state.screen = 'trends';
  state.fileSection = 'compose';
  state.trendsError = null;
  state.documentReport = null;
  state.settingReport = null;
  render();
  void loadDocumentHistory();
  void loadSettingHistory();
}

async function loadDocumentHistory() {
  if (!account) return;
  try {
    const data = await api('/document-topics', {filters: {limit: 8}});
    state.documentHistory = data.items || [];
  } catch (error) {
    state.documentHistory = [];
    if (state.screen === 'trends') notify(`历史选题读取失败：${error.message}`, 'error');
  }
  if (state.screen === 'trends') render();
}

async function openDocumentReport(id) {
  try {
    const data = await api(`/document-topics/${id}`);
    state.documentReport = {...data, report: {...data.report, record_id: data.id}};
    state.fileSection = 'history';
    state.screen = 'document-report';
    render();
  } catch (error) {
    notify(`选题记录读取失败：${error.message}`, 'error');
  }
}

async function loadSettingHistory() {
  if (!account) return;
  try {
    const data = await api('/document-topics/expansions', {filters: {limit: 8}});
    state.settingHistory = data.items || [];
  } catch (error) {
    state.settingHistory = [];
    if (state.screen === 'trends') notify(`设定补全历史读取失败：${error.message}`, 'error');
  }
  if (state.screen === 'trends') render();
}

async function openSettingReport(id) {
  try {
    const data = await api(`/document-topics/expansions/${id}`);
    state.settingReport = {...data, report: {...data.report, record_id: data.id}};
    state.fileSection = 'setting';
    state.screen = 'setting-report';
    render();
  } catch (error) {
    notify(`设定补全稿读取失败：${error.message}`, 'error');
  }
}

async function expandSetting() {
  if (state.busy || state.settingLoading) return;
  if (!state.documentFiles.length && !state.documentText.trim()) {
    notify('请先粘贴已有设定或选择文件。', 'error');
    return;
  }
  const form = new FormData();
  for (const file of state.documentFiles) form.append('files', file, file.name);
  if (state.documentText.trim()) form.append('text', state.documentText);
  form.append('instruction', state.expansionNote.trim());
  if (state.modelChoice) form.append('model', state.modelChoice);
  state.settingLoading = true;
  state.trendsError = null;
  render();
  try {
    const job = await api('/document-topics/expand/tasks', {method: 'POST', data: form});
    state.documentFiles = [];
    state.documentText = '';
    recordJob(job);
    void openProgress(job.id);
  } catch (error) {
    state.trendsError = error.message;
    notify(`设定补全提交失败：${error.message}`, 'error');
  } finally {
    state.settingLoading = false;
    render();
  }
}

async function loadTrendSources() {
  const token = key('trends');
  state.trendsLoading = true;
  state.trendsError = null;
  render();
  try {
    const data = await api('/trends/sources');
    if (!current('trends', token)) return;
    state.trends = {available_sources: data.items || []};
    if (state.trendsSelectedSources === null) state.trendsSelectedSources = [...(data.items || [])];
    else if (data.items?.length) {
      const available = new Set(data.items);
      state.trendsSelectedSources = state.trendsSelectedSources.filter(source => available.has(source));
    }
  } catch (error) {
    if (current('trends', token)) state.trendsError = error.message;
  } finally {
    if (current('trends', token)) { state.trendsLoading = false; render(); }
  }
}

function startTrendAnalysis() {
  if (state.busy) return;
  const selectedBooks = [...state.trendsSearchedSelection.values()];
  const topics = [...state.trendsSearchedSelection.keys()];
  const brief = state.trendsQuery.trim();
  if (!topics.length && !brief) {
    notify('请至少选择热点，或写一段选题要求。', 'error', 5000);
    return;
  }
  const payload = {topics, brief, sources: [...(state.trendsSelectedSources || [])], genre_preference: state.trendsGenre.trim(),
    audience: state.trendsAudience.trim(), instruction: state.trendsNote.trim(), idea_count: 4,
    books: selectedBooks.filter(item => item.url).map(item => ({title: item.title, url: item.url, source: item.source || ''}))};
  if (state.modelChoice) payload.model = state.modelChoice;
  const analysisButton = $('trend-analysis-button');
  setBusy('正在提交热点分析…');
  if (analysisButton) {
    analysisButton.disabled = true;
    analysisButton.textContent = '正在提交…';
  }
  post('/trends/analyze/tasks', payload).then(job => {
    recordJob(job);
    void openProgress(job.id);
  }).catch(error => notify(`提交失败：${error.message}`, 'error', 6000))
    .finally(() => {
      setBusy();
      const button = $('trend-analysis-button');
      if (button) {
        button.disabled = state.trendsLoading;
        button.textContent = '分析并推荐题材';
      }
    });
}

async function searchManualTrends(page = 1) {
  const query = state.trendsQuery.trim();
  if (query.length < 2) {
    notify('请输入至少 2 个字符的主题，再搜索热门小说。', 'error', 5000);
    return;
  }
  if (page === 1) {
    state.trendsSearched = null;
    state.trendsSearchedSelection.clear();
  }
  const token = key('trendSearch');
  state.trendSearchLoading = true;
  render();
  try {
    const data = await api('/trends/search', {filters: {q: query, genre: state.trendsGenre.trim(),
      sources: (state.trendsSelectedSources || []).join(','), page, page_size: 10}});
    if (!current('trendSearch', token)) return;
    state.trendsSearched = data;
    if (page === 1) state.trendsSearchedSelection = new Map();
  } catch (error) {
    if (current('trendSearch', token)) notify(`查询相关热门小说失败：${error.message}`, 'error');
  } finally {
    if (current('trendSearch', token)) { state.trendSearchLoading = false; render(); }
  }
}

function trendRow(item, updateCount, selection = state.trendsSelection) {
  const checked = selection.has(item.title);
  return element('label', {class: 'reuse-character'},
    element('input', {type: 'checkbox', checked, 'aria-label': `选择热点：${item.title}`, change: event => {
      if (event.target.checked) selection.set(item.title, item);
      else selection.delete(item.title);
      updateCount();
    }}),
    element('span', {class: 'trend-row'}, element('strong', {}, item.title),
      element('small', {class: 'trend-meta'}, item.source || '热点',
        item.heat ? ` · 热度 ${Number(item.heat).toLocaleString()}` : '')));
}

function trendSourcePicker() {
  const available = state.trends?.available_sources || [];
  if (!available.length) return null;
  const selected = state.trendsSelectedSources || available;
  const details = element('details', {class: 'trend-source-picker'});
  const label = selected.length === available.length ? '全部网站' : selected.length ? `${selected.length} 个网站` : '未选择网站';
  details.append(element('summary', {class: 'button secondary'}, `书籍来源：${label}⌄`),
    element('div', {class: 'trend-source-options'}, ...available.map(source => element('label', {class: 'trend-source-option'},
      element('input', {type: 'checkbox', checked: selected.includes(source), 'aria-label': `选择来源：${source}`,
        change: event => {
          const next = new Set(state.trendsSelectedSources || available);
          if (event.target.checked) next.add(source); else next.delete(source);
          state.trendsSelectedSources = [...next];
          state.trendsSearched = null;
          state.trendsSearchedSelection.clear();
          render();
          const reopened = document.querySelector('.trend-source-picker');
          if (reopened) reopened.open = true;
        }}), element('span', {}, source)))));
  return details;
}

function documentFileSize(bytes) {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

async function analyzeDocumentTopics() {
  if (state.busy || state.trendsLoading) return;
  if (!state.documentFiles.length && !state.documentText.trim()) {
    notify('请先选择文件或粘贴文本。', 'error');
    return;
  }
  const form = new FormData();
  for (const file of state.documentFiles) form.append('files', file, file.name);
  if (state.documentText.trim()) form.append('text', state.documentText);
  form.append('instruction', state.trendsNote.trim());
  form.append('genre_preference', state.trendsGenre.trim());
  form.append('audience', state.trendsAudience.trim());
  form.append('idea_count', '4');
  if (state.modelChoice) form.append('model', state.modelChoice);
  state.trendsLoading = true;
  state.trendsError = null;
  render();
  try {
    const job = await api('/document-topics/analyze/tasks', {method: 'POST', data: form});
    state.documentFiles = [];
    state.documentText = '';
    recordJob(job);
    void openProgress(job.id);
  } catch (error) {
    state.trendsError = error.message;
    notify(`文件分析提交失败：${error.message}`, 'error');
  } finally {
    state.trendsLoading = false;
    render();
  }
}

function trendsView() {
  const picker = element('input', {type: 'file', multiple: true,
    accept: '.txt,.md,.markdown,.docx,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document'});
  picker.addEventListener('change', () => {
    const known = new Set(state.documentFiles.map(file => `${file.name}:${file.size}:${file.lastModified}`));
    for (const file of [...picker.files]) {
      if (state.documentFiles.length >= 5) {
        notify('一次最多选择 5 个文件。', 'error');
        break;
      }
      const key = `${file.name}:${file.size}:${file.lastModified}`;
      if (!known.has(key)) { state.documentFiles.push(file); known.add(key); }
    }
    render();
  });
  const genre = element('input', {maxlength: 40, value: state.trendsGenre,
    placeholder: '默认：都市、玄幻、言情、悬疑等网文类型'});
  genre.addEventListener('input', event => { state.trendsGenre = event.target.value; });
  const audience = element('input', {maxlength: 40, value: state.trendsAudience});
  audience.addEventListener('input', event => { state.trendsAudience = event.target.value; });
  const note = element('textarea', {maxlength: 2000, rows: 3,
    placeholder: '例如：希望保留废稿里的旧港设定，但换成轻松基调'}, state.trendsNote);
  note.addEventListener('input', event => { state.trendsNote = event.target.value; });
  const expansionNote = element('textarea', {maxlength: 2000, rows: 3,
    placeholder: '例如：保留已有力量来源和境界名称，只补充晋升代价、日常限制和势力冲突'}, state.expansionNote);
  expansionNote.addEventListener('input', event => { state.expansionNote = event.target.value; });
  const paste = element('textarea', {maxlength: 25000, rows: 8,
    placeholder: '也可以直接粘贴小说片段、设定或素材，最多 25,000 字符'}, state.documentText);
  const pasteCount = muted(`${state.documentText.length} / 25000 字符`);
  paste.addEventListener('input', event => {
    state.documentText = event.target.value;
    pasteCount.textContent = `${state.documentText.length} / 25000 字符`;
    const has = state.documentFiles.length > 0 || Boolean(state.documentText.trim());
    submit.disabled = state.busy || state.trendsLoading || state.settingLoading || !has;
    expand.disabled = state.busy || state.trendsLoading || state.settingLoading || !has;
  });
  const files = state.documentFiles.length ? stack(
    ...state.documentFiles.map((file, index) => element('div', {class: 'document-file'},
      element('span', {}, element('strong', {}, file.name), muted(` ${documentFileSize(file.size)}`)),
      button('移除', () => { state.documentFiles.splice(index, 1); render(); }, 'secondary'))),
    actions(button('清空文件', () => { state.documentFiles = []; render(); }, 'secondary'))) :
    muted('还没有选择文件。');
  const hasInput = state.documentFiles.length > 0 || Boolean(state.documentText.trim());
  const submit = button(state.trendsLoading ? '正在上传并分析…' : '分析并推荐题材', analyzeDocumentTopics,
    'primary', state.busy || state.trendsLoading || state.settingLoading || !hasInput);
  const expand = button(state.settingLoading ? '正在补全…' : '补充世界观', expandSetting, 'secondary',
    state.busy || state.trendsLoading || state.settingLoading || !hasInput);
  const left = panel('文件选题', stack(
    muted('上传小说文稿、废稿、设定或参考文本，系统会通读文件内容并提炼可开写的原创题材；文件只用于本次分析，不会写入小说项目。'),
    element('div', {class: 'document-drop'}, element('strong', {}, '选择文件'), picker,
      muted('支持 TXT、Markdown、DOCX；最多 5 个文件，单个不超过 10MB，总读取约 6 万字符。')),
    files,
    element('div', {class: 'document-paste'}, element('strong', {}, '或粘贴文本'), paste, pasteCount),
    state.trendsError ? prose(`读取失败：${state.trendsError}`) : null), null,
    actions(button('返回书架', () => { state.screen = 'project'; render(); }, 'secondary')));
  const right = panel('分析设置', stack(
    element('label', {class: 'control'}, '类型偏好', genre),
    element('label', {class: 'control'}, '目标读者', audience),
    element('label', {class: 'control'}, '题材补充要求（可选）', note),
    element('label', {class: 'control'}, '设定补全要求（可选）', expansionNote),
    actions(submit, expand),
    muted('「分析并推荐题材」会提炼新的原创题材；「补充世界观」则把你粘贴的设定当作既定事实，只补全世界、力量体系、职介、社会和剧情细节，不重新拆题。')), '给出可直接开写的题材方向。');
  const history = panel('历史选题', state.documentHistory === null ? muted('正在读取历史选题…') :
    state.documentHistory.length ? stack(...state.documentHistory.map(item => element('div', {class: 'document-file'},
      element('span', {}, element('strong', {}, (item.file_names || []).join('、') || '文本选题'),
        muted(` · ${item.idea_count || 0} 个方案 · ${new Date(item.created_at).toLocaleString()}`)),
      button('查看', () => openDocumentReport(item.id), 'secondary')))) :
    muted('还没有保存的选题记录。'), '分析结果会保存在数据库，可随时回来查看。');
  const settingHistory = panel('设定补全历史', state.settingHistory === null ? muted('正在读取设定补全记录…') :
    state.settingHistory.length ? stack(...state.settingHistory.map(item => element('div', {class: 'document-file'},
      element('span', {}, element('strong', {}, item.title || (item.file_names || []).join('、') || '世界观补全稿'),
        muted(` · ${item.input_chars || 0} 字符 · ${new Date(item.created_at).toLocaleString()}`)),
      button('查看', () => openSettingReport(item.id), 'secondary')))) :
    muted('还没有保存的设定补全稿。'), '补全稿会保存在数据库，可随时回来查看。');
  if (state.fileSection === 'history') return stack(history);
  if (state.fileSection === 'setting') return stack(settingHistory);
  return element('div', {}, stack(
    panel('文件选题', muted('把已经写过的文稿、废稿、参考文本或一段素材交给系统，可以提炼原创选题，也可以在你已有设定上直接补全细节。')),
    element('div', {class: 'layout'}, left, right),
    history,
    settingHistory));
}

function documentReportView() {
  if (!state.documentReport) return empty('正在读取选题记录', '请稍候。');
  const data = state.documentReport;
  const origin = data.source_type === 'text' ? '粘贴文本'
    : data.source_type === 'mixed' ? '文件与粘贴文本' : (data.file_names || []).join('、');
  return stack(
    panel('历史选题', muted(`来源：${origin} · ${data.input_chars || 0} 字符`),
      actions(button('返回历史选题', () => {
        state.documentReport = null;
        state.fileSection = 'history';
        state.screen = 'trends';
        render();
      }, 'secondary'))),
    trendReportView(data.report));
}

function settingExpansionView(report) {
  const blocks = [
    ['世界总览', report.world_overview],
    ['力量体系', report.power_system],
    ['职介/职业体系', report.profession_system],
    ['社会与日常', report.society],
    ['势力与冲突', report.factions],
  ].filter(([, text]) => text);
  return stack(
    panel('设定补全稿', stack(
      element('h2', {}, report.title || '世界观补全'),
      prose(report.core_concept),
      report.record_id ? muted('已保存到设定补全历史。') : null,
      actions(button('复制完整设定', async () => {
        const text = [report.title, report.core_concept, ...blocks.map(([label, value]) => `${label}\n${value}`),
          ...(report.story_hooks?.length ? [`剧情钩子\n${report.story_hooks.map(item => `- ${item}`).join('\n')}`] : [])]
          .filter(Boolean).join('\n\n');
        try {
          await navigator.clipboard.writeText(text);
          notify('完整设定已复制。');
        } catch (error) {
          notify('复制失败，请手动选择文本。', 'error');
        }
      }, 'secondary')))),
    ...blocks.map(([label, value]) => panel(label, prose(value))),
    report.story_hooks?.length ? panel('剧情钩子', stack(
      ...report.story_hooks.map((item, index) => element('p', {class: 'prose'}, `${index + 1}. ${item}`)))) : null,
    report.preserved_elements?.length ? panel('保留的原始设定', stack(
      ...report.preserved_elements.map(item => element('p', {class: 'prose'}, item)))) : null,
    report.additions?.length ? panel('本次新增', stack(
      ...report.additions.map(item => element('p', {class: 'prose'}, item)))) : null,
    report.open_questions?.length ? panel('待确认', stack(
      ...report.open_questions.map(item => element('p', {class: 'prose'}, item)))) : null);
}

function settingReportView() {
  if (!state.settingReport) return empty('正在读取设定补全稿', '请稍候。');
  const data = state.settingReport;
  const origin = (data.file_names || []).join('、') || '粘贴文本';
  return stack(
    panel('设定补全稿', muted(`来源：${origin} · ${data.input_chars || 0} 字符`),
      actions(button('返回设定补全', () => {
        state.settingReport = null;
        state.fileSection = 'setting';
        state.screen = 'trends';
        render();
      }, 'secondary'))),
    settingExpansionView(data.report));
}

async function loadForeshadows(page = 1) {
  if (!state.project || state.foreshadowLoading) return;
  state.foreshadowLoading = true;
  render();
  try {
    state.foreshadowPage = await api(`/writing/projects/${state.project.id}/foreshadows`, {filters: {
      page, page_size: 5, status: state.foreshadowStatus, category: state.foreshadowCategory,
      level: state.foreshadowLevel}});
  } catch (error) {
    notify(`伏笔读取失败：${error.message}`, 'error');
  } finally {
    state.foreshadowLoading = false;
    if (state.screen === 'project' && state.tab === 'foreshadows') render();
  }
}

async function loadMisc(page = 1) {
  if (!state.project || state.miscLoading) return;
  state.miscLoading = true;
  render();
  try {
    state.miscPage = await api(`/writing/projects/${state.project.id}/misc-notes`, {filters: {
      page, page_size: 5, note_type: state.miscType, scope: state.miscScope}});
  } catch (error) {
    notify(`杂记读取失败：${error.message}`, 'error');
  } finally {
    state.miscLoading = false;
    if (state.screen === 'project' && state.tab === 'misc') render();
  }
}

async function loadStoryVolumes() {
  if (!state.project || state.miscVolumes?.length) return;
  const outline = state.outline || state.outlines?.[0];
  if (!outline) { state.miscVolumes = []; return; }
  try {
    state.miscVolumes = await allRows('/outline-volumes', {outline_id: outline.id});
  } catch {
    state.miscVolumes = [];
  }
}

// 故事档案首次加载前的下拉选项兜底，与 api/story_notes_api.py 保持一致。
const foreshadowStatusFallback = {
  planned: '待预埋', planted: '已预埋', consumed: '已消费', abandoned: '已废弃',
};
const foreshadowCategoryFallback = {
  identity: '身份秘密', treasure: '秘宝奇物', event: '事件真相', relationship: '关系伏笔',
  ability: '能力来历', world: '世界规则', prophecy: '预言征兆', debt: '人情仇恨',
  location: '地点秘密', other: '其他',
};
const foreshadowLevelFallback = {
  short: '短期伏笔', volume: '卷级伏笔', book: '全书级伏笔',
};
const miscTypeFallback = {
  event: '关键事件', item: '独特物品', beast: '灵兽', passerby: '路人角色',
  technique: '功法技能', location: '地点场所', custom: '其他',
};
const miscScopeFallback = {volume: '卷级杂记', global: '全局杂记'};

function storyDetail(title, body) {
  openAction({
    title, description: '', submit: '关闭', fields: [],
    extra: stack(body),
    send: async () => ({}),
    success: () => ' ',
    after: () => {},
  });
}

function storyPaging(page, reload) {
  if (!page) return null;
  const totalPages = Math.max(1, Math.ceil(page.total / page.page_size));
  return element('div', {class: 'actions story-paging'},
    button('上一页', () => reload(page.page - 1), 'secondary', page.page <= 1),
    element('span', {class: 'muted'}, `第 ${page.page} / ${totalPages} 页 · 共 ${page.total} 条`),
    button('下一页', () => reload(page.page + 1), 'secondary', !page.has_more));
}

function localPaging(pageNo, totalPages, change) {
  if (totalPages <= 1) return null;
  return element('div', {class: 'actions local-paging'},
    button('上一页', () => change(Math.max(1, pageNo - 1)), 'secondary', pageNo <= 1),
    element('span', {class: 'muted'}, `第 ${pageNo} / ${totalPages} 页`),
    button('下一页', () => change(Math.min(totalPages, pageNo + 1)), 'secondary', pageNo >= totalPages));
}

function foreshadowView() {
  const pane = state.foreshadowPane === 'facts' ? 'facts' : 'foreshadows';
  const tabs = element('div', {class: 'story-pane-tabs'},
    button('伏笔档案', () => { state.foreshadowPane = 'foreshadows'; render(); },
      pane === 'foreshadows' ? 'primary' : 'secondary'),
    button('设定与事实词典', () => { state.foreshadowPane = 'facts'; render(); },
      pane === 'facts' ? 'primary' : 'secondary'));
  if (pane === 'facts') return stack(tabs, factsView());
  const page = state.foreshadowPage;
  const statuses = page?.statuses || foreshadowStatusFallback;
  const categories = page?.categories || foreshadowCategoryFallback;
  const levels = page?.levels || foreshadowLevelFallback;
  const status = element('select', {change: event => {
    state.foreshadowStatus = event.target.value;
    state.foreshadowPage = null;
    void loadForeshadows(1);
  }}, [element('option', {value: 'all'}, '全部状态'), ...Object.entries(statuses).map(([value, label]) =>
    element('option', {value, selected: value === state.foreshadowStatus}, label))]);
  const category = element('select', {change: event => {
    state.foreshadowCategory = event.target.value;
    state.foreshadowPage = null;
    void loadForeshadows(1);
  }}, [element('option', {value: 'all'}, '全部类别'), ...Object.entries(categories).map(([value, label]) =>
    element('option', {value, selected: value === state.foreshadowCategory}, label))]);
  const level = element('select', {change: event => {
    state.foreshadowLevel = event.target.value;
    state.foreshadowPage = null;
    void loadForeshadows(1);
  }}, [element('option', {value: 'all'}, '全部分级'), ...Object.entries(levels).map(([value, label]) =>
    element('option', {value, selected: value === state.foreshadowLevel}, label))]);
  const rows = page?.items?.length ? page.items.map(item => element('div', {class: 'story-row'},
    element('div', {class: 'story-main'}, element('strong', {}, item.title),
      element('div', {class: 'story-tags'}, pill(item.level_label || foreshadowLevelFallback[item.level] || item.level || '全书级伏笔'),
        pill(item.category_label), pill(item.status_label, item.status === 'consumed'),
        item.target_volume_label ? pill(`目标：${item.target_volume_label}`) : null,
        item.planted_outline_label ? pill(item.planted_outline_label) : null,
        item.planted_chapter_span_label ? pill(item.planted_chapter_span_label) :
          item.planted_chapter_label ? pill(item.planted_chapter_label) : null)),
    element('div', {class: 'story-where'}, muted(`消费：${item.consumed_outline_label || '未消费'}${item.consumed_chapter_label ? ` · ${item.consumed_chapter_label}` : ''}`),
      muted(item.summary || '暂无摘要')),
    button('查看', () => storyDetail(item.title, stack(
      element('div', {class: 'story-tags'},
        pill(item.level_label || foreshadowLevelFallback[item.level] || item.level || '全书级伏笔'),
        pill(item.category_label), pill(item.status_label),
        item.target_volume_label ? pill(`目标：${item.target_volume_label}`) : null,
        item.planted_outline_label ? pill(item.planted_outline_label) : null,
        item.planted_chapter_span_label ? pill(item.planted_chapter_span_label) :
          item.planted_chapter_label ? pill(item.planted_chapter_label) : null),
      prose(item.summary || '暂无摘要'), item.details ? prose(item.details) : null,
      muted(`创建/预埋：${item.planted_outline_label || '未关联大纲'}${item.planted_chapter_span_label || item.planted_chapter_label ? ` · ${item.planted_chapter_span_label || item.planted_chapter_label}` : ''}`),
      muted(`消费：${item.consumed_outline_label || '未消费'}${item.consumed_chapter_label ? ` · ${item.consumed_chapter_label}` : ''}`)))))) : [];
  const list = rows.length ? element('div', {class: 'story-list'}, ...rows) :
    empty('还没有伏笔', state.foreshadowLoading ? '正在读取…' : '章节规划会自动写入伏笔，也可以手工新增。');
  return stack(
    tabs,
    element('section', {class: 'story-toolbar'},
      element('div', {class: 'story-toolbar-copy'}, element('strong', {}, '伏笔档案'),
        muted('预埋、消费与来源章节；长内容点开查看')),
      element('div', {class: 'story-toolbar-actions'},
        element('label', {class: 'control'}, '状态', status),
        element('label', {class: 'control'}, '类别', category),
        element('label', {class: 'control'}, '分级', level),
        button('新增伏笔', foreshadowCreateDialog, 'primary'),
        button('刷新', () => loadForeshadows(page?.page || 1), 'secondary', state.foreshadowLoading)),
    page ? storyPaging(page, loadForeshadows) : null),
    list);
}

async function loadFacts() {
  if (!state.project) return;
  try {
    const page = await allRows('/facts', {project_id: state.project.id});
    state.facts = page;
  } catch (error) {
    state.facts = [];
    state.factsError = error.message;
  }
  if (state.screen === 'project' && state.tab === 'foreshadows') render();
}

function factsView() {
  const facts = state.facts || [];
  const pageSize = 3;
  const totalPages = Math.max(1, Math.ceil(facts.length / pageSize));
  const pageNo = Math.min(Math.max(1, Number(state.factsPage) || 1), totalPages);
  const rows = facts.slice((pageNo - 1) * pageSize, pageNo * pageSize).map(fact => element('div', {class: 'story-row'},
    element('div', {class: 'story-main'}, element('strong', {}, fact.name),
      element('div', {class: 'story-tags'},
        pill(factCategoryNames[fact.category] || fact.category),
        fact.first_chapter ? pill(`首现第 ${fact.first_chapter} 章`) : null,
        fact.status !== 'active' ? pill(fact.status === 'revealed' ? '已揭示' : '已停用', true) : null)),
    element('div', {class: 'story-where'}, prose(fact.value || fact.known || '未填写'),
      fact.truth ? muted(`真相：${fact.truth}`) : null),
    button('删除', () => deleteFact(fact), 'danger')));
  return panel('设定与事实词典',
    rows.length ? stack(element('div', {class: 'story-list'}, ...rows),
      localPaging(pageNo, totalPages, page => { state.factsPage = page; render(); }))
      : empty('还没有登记事实', state.factsError ? `读取失败：${state.factsError}` : '生成正文后，事后摘要会把年龄、时间线、金额、物品归属等硬事实自动登记到这里。'),
    '跨章节不能改口的数字与归属；写正文时会注入，避免现场编数字。',
    button('刷新', loadFacts, 'secondary'));
}

const factCategoryNames = {number: '数字', timeline: '时间线', item: '物品归属',
  term: '设定名词', promise: '承诺与代价', other: '其他'};

async function deleteFact(fact) {
  if (!confirm(`删除事实「${fact.name}」？后续章节将不再注入这条。`)) return;
  try {
    await api(`/facts/${fact.id}`, {method: 'DELETE'});
    notify('事实已删除。');
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  }
  await loadFacts();
}

function miscView() {
  const page = state.miscPage;
  const types = page?.types || miscTypeFallback;
  const scopes = page?.scopes || miscScopeFallback;
  const typeCounts = page?.type_counts || {};
  const scopeCounts = page?.scope_counts || {};
  const allTypeCount = Object.values(typeCounts).reduce((sum, value) => sum + Number(value || 0), 0);
  const allScopeCount = Object.values(scopeCounts).reduce((sum, value) => sum + Number(value || 0), 0);
  const type = element('select', {change: event => {
    state.miscType = event.target.value;
    state.miscPage = null;
    void loadMisc(1);
  }}, [element('option', {value: 'all'}, `全部分类（${allTypeCount}）`),
    ...Object.entries(types).map(([value, label]) => element('option', {value,
      selected: value === state.miscType}, `${label}（${typeCounts[value] || 0}）`))]);
  const scope = element('select', {change: event => {
    state.miscScope = event.target.value;
    state.miscPage = null;
    void loadMisc(1);
  }}, [element('option', {value: 'all'}, `全部范围（${allScopeCount}）`),
    ...Object.entries(scopes).map(([value, label]) => element('option', {value,
      selected: value === state.miscScope}, `${label}（${scopeCounts[value] || 0}）`))]);
  const rows = page?.items?.length ? page.items.map(item => element('div', {class: 'story-row'},
    element('div', {class: 'story-main'}, element('strong', {}, item.title),
      element('div', {class: 'story-tags'}, pill(item.scope_label || miscScopeFallback[item.scope] || item.scope || '全局杂记'),
        pill(item.type_label), item.volume_label ? pill(item.volume_label) : null,
        item.merged_at ? pill('已归并') : null, item.manual_override ? pill('人工编辑') : null,
        item.first_chapter_label ? pill(item.first_chapter_label) : null,
        item.last_chapter_label ? pill(item.last_chapter_label) : null)),
    element('div', {class: 'story-where'}, muted(item.summary || '暂无摘要')),
    element('div', {class: 'story-row-actions'},
      button('编辑', () => miscTypeDialog(item), 'secondary'),
      button('查看', () => storyDetail(item.title, stack(
        element('div', {class: 'story-tags'}, pill(item.scope_label || miscScopeFallback[item.scope] || item.scope || '全局杂记'),
          pill(item.type_label), item.volume_label ? pill(item.volume_label) : null,
          item.merged_at ? pill('已归并') : null, item.manual_override ? pill('人工编辑') : null,
          item.first_chapter_label ? pill(item.first_chapter_label) : null,
          item.last_chapter_label ? pill(item.last_chapter_label) : null),
        prose(item.summary || '暂无摘要'), item.details ? prose(item.details) : null,
        muted(`来源：${item.source === 'manual' ? '手工记录' :
          item.source === 'volume_merge' ? '卷末AI归并' : '正文分析'}`))))))) : [];
  const list = rows.length ? element('div', {class: 'story-list'}, ...rows) :
    empty('还没有杂记', state.miscLoading ? '正在读取…' : '正文一致性核对会自动整理关键事件、物品、灵兽、路人和功法。');
  return stack(
    element('section', {class: 'story-toolbar'},
      element('div', {class: 'story-toolbar-copy'}, element('strong', {}, '杂记'),
        muted('卷级杂记每章更新，卷末自动归并全局；可查看卷级原始记录或全局长期记录。')),
      element('div', {class: 'story-toolbar-actions'},
        element('label', {class: 'control'}, '分类筛选', type),
        element('label', {class: 'control'}, '范围', scope),
        button('新增杂记', miscCreateDialog, 'primary'),
        button('刷新', () => loadMisc(page?.page || 1), 'secondary', state.miscLoading)),
      page ? storyPaging(page, loadMisc) : null),
    list);
}

function miscTypeDialog(item) {
  const projectId = state.project.id;
  const types = state.miscPage?.types || miscTypeFallback;
  const scopes = state.miscPage?.scopes || miscScopeFallback;
  const volumeChoices = [{value: '', label: '全局/不指定'}].concat(
    (state.miscVolumes || []).map(volume => ({value: String(volume.id),
      label: `第 ${volume.volume_number} 卷 · ${volume.title}`})));
  openAction({title: '编辑杂记', description: `修改「${item.title}」的范围、分类和内容。`,
    submit: '保存杂记', fields: [
      {name: 'note_type', label: '杂记类型', type: 'select', value: item.note_type,
        choices: Object.entries(types).map(([value, label]) => ({value, label}))},
      {name: 'scope', label: '范围', type: 'select', value: item.scope || 'global',
        choices: Object.entries(scopes).map(([value, label]) => ({value, label}))},
      {name: 'volume_id', label: '所属卷（卷级杂记选择）', type: 'select',
        value: item.volume_id ? String(item.volume_id) : '', choices: volumeChoices},
      {name: 'summary', label: '摘要', type: 'textarea', value: item.summary || '', rows: 3, maxlength: 4000},
      {name: 'details', label: '详细内容', type: 'textarea', value: item.details || '', rows: 6, maxlength: 20000},
    ],
    send: data => api(`/writing/projects/${projectId}/misc-notes/${item.id}`,
      {method: 'PATCH', data: {...data,
        volume_id: data.scope === 'volume' ? Number(data.volume_id) || null : null}}),
    success: () => '杂记已更新。',
    after: () => loadMisc(state.miscPage?.page || 1)});
}

function foreshadowCreateDialog() {
  const projectId = state.project.id;
  const volumeChoices = [{value: '', label: '不指定（短期/全书级可留空）'}].concat(
    (state.miscVolumes || []).map(volume => ({value: String(volume.id),
      label: `第 ${volume.volume_number} 卷 · ${volume.title}`})));
  openAction({title: '新增伏笔',
    description: '短期伏笔 20 章内回收；卷级伏笔必须选择目标卷；全书级伏笔只能在全书前 70% 埋下。',
    submit: '保存伏笔', fields: [
      {name: 'title', label: '伏笔名称', type: 'text', required: true, maxlength: 200},
      {name: 'level', label: '分级', type: 'select', value: 'short',
        choices: Object.entries(foreshadowLevelFallback).map(([value, label]) => ({value, label}))},
      {name: 'target_volume_id', label: '目标卷（卷级伏笔必选）', type: 'select', value: '',
        choices: volumeChoices},
      {name: 'category', label: '类别', type: 'select', value: 'identity', choices: Object.entries(foreshadowCategoryFallback).map(([value, label]) => ({value, label}))},
      {name: 'summary', label: '摘要', type: 'textarea', rows: 3, maxlength: 4000},
      {name: 'details', label: '详细内容', type: 'textarea', rows: 6, maxlength: 20000},
    ],
    send: data => post(`/writing/projects/${projectId}/foreshadows`, {
      ...data, target_volume_id: data.level === 'volume' ? Number(data.target_volume_id) || null : null}),
    success: () => '伏笔已保存。',
    after: () => loadForeshadows(1),
  });
}

function miscCreateDialog() {
  const projectId = state.project.id;
  const volumeChoices = [{value: '', label: '全局/不指定'}].concat(
    (state.miscVolumes || []).map(volume => ({value: String(volume.id),
      label: `第 ${volume.volume_number} 卷 · ${volume.title}`})));
  openAction({title: '新增杂记', description: '手工记录关键事件、物品、灵兽、路人和功法等长期信息。',
    submit: '保存杂记', fields: [
      {name: 'title', label: '名称', type: 'text', required: true, maxlength: 200},
      {name: 'note_type', label: '分类', type: 'select', value: 'event', choices: Object.entries(miscTypeFallback).map(([value, label]) => ({value, label}))},
      {name: 'scope', label: '范围', type: 'select', value: 'global',
        choices: Object.entries(miscScopeFallback).map(([value, label]) => ({value, label}))},
      {name: 'volume_id', label: '所属卷（卷级杂记选择）', type: 'select', value: '', choices: volumeChoices},
      {name: 'summary', label: '摘要', type: 'textarea', rows: 3, maxlength: 4000},
      {name: 'details', label: '详细内容', type: 'textarea', rows: 6, maxlength: 20000},
    ],
    send: data => post(`/writing/projects/${projectId}/misc-notes`, {
      ...data, volume_id: data.scope === 'volume' ? Number(data.volume_id) || null : null}),
    success: () => '杂记已保存。',
    after: () => loadMisc(1),
  });
}

function rememberedProject() {
  try { return Number(localStorage.getItem(`mojian-project-${account.id}`)); } catch { return null; }
}

async function loadLibrary(preferred = state.project?.id ?? rememberedProject(), options = {}) {
  const token = key('library');
  const previousScreen = state.screen;
  const previousProjectId = state.project?.id;
  const previousTab = state.tab;
  const previousChapterId = state.chapterId;
  const previousCharacterOutlineId = state.characterOutlineId;
  const preserveScreen = options.preserveScreen ?? ['tasks', 'progress', 'trash'].includes(previousScreen);
  const openTarget = options.openTarget !== false;
  connection('连接中', 'waiting');
  try {
    const projects = await allRows('/projects');
    if (!current('library', token)) return;
    state.projects = projects.reverse();
    state.libraryError = false;
    connection('数据已连接', 'ready');
    renderLibrary();
    const target = state.projects.find((project) => project.id === preferred) ?? state.projects[0];
    if (!openTarget) {
      state.project = null;
      render();
    } else if (preserveScreen) {
      if (previousProjectId && state.projects.some(project => project.id === previousProjectId)) {
        state.project = state.projects.find(project => project.id === previousProjectId);
      } else {
        state.project = null;
      }
      render();
    } else if (target) {
      await openProject(target.id, {preserveView: target.id === previousProjectId && previousScreen === 'project',
        tab: previousTab, forceTab: options.initialTab, chapterId: previousChapterId,
        characterOutlineId: previousCharacterOutlineId});
    }
    else { state.project = null; render(); }
  } catch (error) {
    if (!current('library', token)) return;
    state.libraryError = true;
    connection('暂未连接', 'error');
    renderLibrary();
    notify(`无法读取项目：${error.message}。请确认服务和数据库已启动。`, 'error');
    render();
  }
}

async function openProject(projectId, options = {}) {
  const preserveView = options.preserveView === true;
  stopProgress();
  state.screen = 'project';
  const token = key('project');
  for (const name of ['outline', 'volume', 'chapters', 'chapter', 'characters', 'consistency']) key(name);
  Object.assign(state, {project: state.projects.find((item) => item.id === projectId) ?? null, worlds: [], outlines: [],
    tab: options.forceTab || (preserveView ? (options.tab || 'overview') : 'overview'),
    outline: null, volumes: null, volume: null, beats: null, page: null,
    chapter: null, chapterId: preserveView ? options.chapterId ?? null : null, chapterLoading: false, chapterListError: null, outlineError: null,
    volumeError: null, projectLoading: true, projectError: null, projectStats: null,
    characters: null, characterProfiles: null, characterProgress: null, characterError: null, characterLoading: false,
    characterOutlineId: preserveView ? options.characterOutlineId ?? null : null, characterPage: 1,
    consistencyPage: null, consistencyLoading: false, consistencyError: null, consistencySelection: new Map(),
    volumeIndex: null, consistencyReport: null, overviewPage: 1, chapterReadPage: 1,
    healthReport: null, healthDiff: null, healthSnapshots: [], healthLoading: false, healthPage: 1,
    bookConsistency: null, bookConsistencyLoading: false, bookConsistencyError: null, bookConsistencyIssuePage: 1,
    healthSelected: new Set(), healthIgnored: new Set(),
    healthFilter: {level: 'all', kind: 'all', q: '', from: '', to: '', unhandled: true},
    foreshadowPane: 'foreshadows', factsPage: 1, foreshadowLevel: 'all',
    miscScope: 'all', miscVolumes: [],
    humanizeRows: null, humanizeLoading: false, humanizeSelected: new Set(), humanizeOnlyAbove: true, humanizePage: 1,
    readerReport: null, readerCheckedAt: null, readerLoading: false, readerError: null,
    readerPage: 1, readerSubmitting: false, readerJobId: null,
    chapterReadPage: 1});
  notify();
  renderLibrary();
  render();
  try {
    const [project, worlds, outlines, projectStats] = await Promise.all([
      api(`/projects/${projectId}`), allRows('/worlds', {project_id: projectId, is_current: true}),
      allRows('/outlines', {project_id: projectId}).then(rows => rows.filter(row => String(row.project_id) === String(projectId))),
      api(`/writing/projects/${projectId}/stats`).catch(() => null),
    ]);
    if (!current('project', token)) return;
    Object.assign(state, {project, worlds, outlines: outlines.reverse(), projectStats});
    try { localStorage.setItem(`mojian-project-${account.id}`, String(projectId)); } catch { /* optional */ }
  } catch (error) {
    if (current('project', token)) state.projectError = error.message;
  } finally {
    if (current('project', token)) {
      state.projectLoading = false;
      render();
      if (!state.projectError && state.tab !== 'overview') void activate(state.tab);
    }
  }
}

function panel(title, content, subtitle, aside) {
  return element('section', {class: 'panel'}, element('header', {class: 'panel-head'},
    element('div', {}, element('h2', {}, title), subtitle ? muted(subtitle) : null), aside), content);
}

function empty(title, message, action = null) {
  return element('section', {class: 'panel empty'}, element('h2', {}, title), element('p', {}, message), action);
}

function details(...entries) {
  return element('dl', {class: 'details'}, entries.filter(([, value]) => value).map(([label, value]) =>
    element('div', {}, element('dt', {}, label), element('dd', {class: 'prose'}, value))));
}

function selectedRow(label, sub, isCurrent, click) {
  return element('button', {type: 'button', class: 'row-button', 'aria-current': String(isCurrent), click},
    element('strong', {}, label), sub ? element('small', {}, sub) : null);
}

function hero(project, compact = false) {
  const pageNames = {overview: '作品概览', workshop: '创作工作台', characters: '角色档案', outline: '章节大纲', chapters: '正文创作', health: '全书体检', bookconsistency: '全书一致性', humanize: 'AI 消痕', reader: '读者评审团', consistency: '一致性核对'};
  const heroActions = element('div', {class: 'actions hero-actions'},
    button('导出小说', exportDialog, 'secondary', state.busy || state.projectLoading || Boolean(state.projectError)),
    importedBook() ? null : mutationButton(project.is_public ? '取消发布' : '发布书籍', togglePublication, 'secondary',
      state.busy || state.projectLoading || Boolean(state.projectError)),
    project.is_public ? element('a', {class: 'button secondary', href: `/public.html?book=${project.id}`}, '公开阅读 ↗') : null,
    !compact && !importedBook() && !readOnlyProject() && project.status !== 'completed'
      ? button('标记完本', markProjectCompleted, 'secondary', state.busy || state.projectLoading || Boolean(state.projectError))
      : null,
    // 删除/回收站属于项目管理，导入作品也允许；用普通 button 避免被写操作门禁隐藏。
    button('移入回收站', moveProjectToTrash, 'secondary', state.busy || state.projectLoading || Boolean(state.projectError)));
  return element('section', {class: `hero project-hero${compact ? ' compact' : ' overview-hero'}`},
    compact ? null : element('span', {class: 'hero-cover', 'aria-hidden': 'true'},
      Array.from(project.title || '书')[0]),
    element('p', {class: 'eyebrow'}, compact ? `作品工作区 · ${pageNames[state.tab] || '作品'}` : '小说项目'),
    element('h1', {}, project.title || '未命名小说'), !compact && project.premise ? element('p', {}, project.premise) : null,
    element('div', {class: 'hero-meta'}, pill(project.genre || '小说'), pill(statusNames[project.status] ?? '未知状态'),
      project.imported_from ? pill(`导入 · ${project.imported_from}`, true) : null,
      pill(project.is_public ? '已发布到公共书架' : '未发布'),
      project.tone ? pill(project.tone) : null,
      account?.is_admin ? pill(`所属账号：${projectOwner(project)}`) : null),
    importedBook() ? muted('导入的作品只支持阅读正文；续写、润色、生成、一致性核对等功能已禁用。') : null,
    readOnlyProject() ? muted('管理员只读查看：可阅读和导出，编辑与生成由所属账号操作。') : null,
    heroActions);
}

const projectPages = [
  ['overview', '作品概览', '查看项目设定与创作进度'],
  ['characters', '角色档案', '人物与阶段记录'],
  ['workshop', '创作工作台', '世界观、势力、角色与剧情分配'],
  ['chapters', '正文创作', '章节目录与正文编辑'],
  ['health', '全书体检', '筛选检查项并逐条处理'],
  ['bookconsistency', '全书一致性', '书级覆盖、问题生命周期与正典状态'],
  ['humanize', 'AI 消痕', '批量扫描并改写 AI 痕迹'],
  ['reader', '读者评审团', '多位读者独立评审并汇总修改建议'],
  ['foreshadows', '伏笔档案', '预埋、消费与来源章节'],
  ['misc', '杂记', '事件、物品、灵兽、路人与功法'],
];
const projectPageIcons = {
  overview: '⌂', characters: '◉', workshop: '◇', chapters: '✎', health: '✚',
  humanize: '✦', foreshadows: '⚑', misc: '✧', outline: '▤', consistency: '✓',
  bookconsistency: '◎', reader: '◉',
};

function renderProjectNavigation() {
  const nav = $('project-navigation');
  const visible = Boolean(state.project && state.screen === 'project');
  nav.hidden = !visible;
  if (!visible) return;
  const switcher = element('select', {class: 'project-switcher', 'aria-label': '切换当前作品',
    title: '切换作品',
    disabled: state.busy || state.projectLoading || state.projects.length < 2,
    change: event => {
      const project = state.projects.find(item => String(item.id) === event.target.value);
      if (project && project.id !== state.project?.id) void openProject(project.id);
    }},
    ...state.projects.map(project => element('option', {value: project.id,
      selected: String(project.id) === String(state.project.id)},
    `${project.title || '未命名小说'}${account?.is_admin && String(project.account_id) !== String(account.id) ? ` · ${projectOwner(project)}` : ''}`)));
  nav.replaceChildren(switcher,
    ...projectPages.filter(([page]) => (page !== 'consistency' || !readOnlyProject()) && (!importedBook() || !['consistency', 'bookconsistency', 'health', 'humanize'].includes(page))).map(([page, title, description]) =>
      element('button', {type: 'button', class: 'project-page-link', 'aria-current': String(state.tab === page),
        title: description, disabled: state.busy || state.projectLoading, click: () => void activate(page)},
      element('span', {class: 'project-page-icon', 'aria-hidden': 'true'},
        projectPageIcons[page] || '·'),
      element('span', {class: 'project-page-copy'}, element('strong', {}, title)))));
}

async function togglePublication() {
  const project = state.project;
  if (!project || readOnlyProject() || state.busy) return;
  const publish = !project.is_public;
  if (!window.confirm(publish ?
    `发布《${project.title}》后，所有人无需登录即可阅读简介和全部已有正文，之后的正文修改和新增章节也会自动公开。确定发布吗？` :
    `确定取消发布《${project.title}》吗？取消后将从公共书架移除。`)) return;
  const requestingAccount = account;
  setBusy(publish ? '正在发布书籍…' : '正在取消发布…');
  render();
  try {
    const updated = await api(`/projects/${project.id}`, {method: 'PATCH', data: {is_public: publish}});
    if (account !== requestingAccount) return;
    state.projects = state.projects.map(item => item.id === updated.id ? updated : item);
    if (state.project?.id === updated.id) state.project = updated;
    notify(publish ? '书籍已发布，后续正文更新将自动同步到公共书架。' : '已取消发布，书籍已从公共书架移除。');
  } catch (error) {
    if (account === requestingAccount) notify(`操作失败：${error.message}`, 'error');
  } finally {
    if (account === requestingAccount) { setBusy(); render(); }
  }
}

async function markProjectCompleted() {
  const project = state.project;
  if (!project || state.busy) return;
  if (!window.confirm(`确认将《${project.title || '未命名小说'}》标记为完本吗？完本前需要通过当前书级一致性核对。`)) return;
  const requestingAccount = account;
  setBusy('正在检查完本条件…');
  render();
  try {
    const updated = await api(`/projects/${project.id}`, {method: 'PATCH', data: {status: 'completed'}});
    if (account !== requestingAccount) return;
    state.project = updated;
    state.projects = (state.projects || []).map(item => item.id === updated.id ? updated : item);
    notify('作品已标记为完本。');
  } catch (error) {
    if (account === requestingAccount) notify(`无法标记完本：${error.message}`, 'error');
  } finally {
    if (account === requestingAccount) { setBusy(); render(); }
  }
}

function worldTemplateData(world) {
  const raw = world?.template;
  if (!raw) return null;
  if (typeof raw === 'object') return raw;
  try { return JSON.parse(raw); } catch { return null; }
}

function worldTemplateView(world) {
  const tpl = worldTemplateData(world);
  if (!tpl) return null;
  const line = (label, value) => value ? element('p', {class: 'world-line'}, element('strong', {}, `${label}：`), value) : null;
  const section = (title, ...children) => element('section', {class: 'world-template-section'},
    element('h3', {}, title), ...children.filter(Boolean));
  return element('div', {class: 'world-template'},
    tpl.target_word_count ? section('【全书预期】', line('全书预期字数', `${Number(tpl.target_word_count).toLocaleString()} 字`),
      line('第一卷目标字数', `${Math.max(1, Math.round(Number(tpl.target_word_count) * .15)).toLocaleString()}—${Math.max(1, Math.round(Number(tpl.target_word_count) * .2)).toLocaleString()} 字`)) : null,
    section('【核心设定】', element('p', {},
      `这是一个${tpl.core_concept || '未知'}的世界，最特殊之处在于${tpl.special_feature || '尚未说明'}。`)),
    section('【类型与基调】', line('类型', tpl.genre), line('基调', tpl.tone)),
    section('【时空与舞台】', line('时代', tpl.era), line('主要地域', tpl.main_regions),
      line('文明/科技水平', tpl.civilization_level)),
    section('【底层规则】', line('世界允许', tpl.allowed), line('世界禁止', tpl.forbidden),
      line('超凡力量或核心技术', tpl.power_core)),
    section('【限制与代价】', line('使用条件', tpl.use_conditions), line('消耗或成本', tpl.costs),
      line('失败后果', tpl.failure_consequences), line('反制方式', tpl.countermeasures)));
}

function overviewParameterDialog(title, body, options = {}) {
  openAction({title, description: '', submit: '关闭', fields: [], extra: stack(body), wide: true,
    leftHeader: Boolean(options.leftHeader),
    send: async () => ({}), success: () => ' ', after: () => {}});
}

function openWorldParameterDialog(world) {
  const project = state.project;
  const rewrite = () => {
    document.querySelector('#action-dialog')?.close();
    worldGenerateDialog(world);
  };
  const body = world ? stack(
    worldTemplateView(world) || stack(prose(world.summary), world.rules ? prose(world.rules) : null),
    element('div', {class: 'world-meta'}, world.era, pill(`世界观 v${world.version_no}`)),
    actions(button('重写世界观', rewrite, 'primary'))) : stack(
    muted('当前还没有世界观。可以根据项目设定直接生成。'),
    actions(button('根据项目设定生成世界观', () => {
      document.querySelector('#action-dialog')?.close();
      worldGenerateDialog(null);
    }, 'primary')));
  overviewParameterDialog('世界观', body);
}

function overview() {
  const world = state.worlds[0];
  const project = state.project;
  const steps = [['世界观', world ? `当前：${world.title}` : '先建立当前世界观'],
    ['角色', '世界观生成后自动创建男女主，之后按大纲补充配角'],
    ['大纲与分卷', state.outlines.length ? `已有 ${state.outlines.length} 个大纲版本` : '生成全书结构与剧情节点'],
    ['章节与正文', '先规划章节，再生成初稿或手动编辑'], ['审读', '检查人物、设定与情节衔接']];
  const stats = state.projectStats;
  const statCard = (label, value) => element('div', {class: 'stat-card'},
    element('strong', {}, Number(value || 0).toLocaleString()), muted(label));
  const statsPanel = stats ? panel('创作统计', element('div', {class: 'stat-grid'},
    statCard('已创作正文总字数', stats.total_words),
    statCard('已完成正文章节', stats.completed_chapters),
    statCard('已创作分卷大纲', stats.outline_volumes),
    statCard('全书预期字数', stats.target_word_count))) : null;
  const parameters = panel('小说参数', element('div', {class: 'parameter-grid'},
    ...[
      ['类型', 'genre'],
      ['故事前提', 'premise'],
      ['状态', 'status'],
      ['发布状态', 'public'],
      ['基调', 'tone'],
      ['时代与背景', 'setting'],
      ['主角目标', 'protagonist_goal'],
      ['篇幅规划', 'target_length'],
      ['全书预期字数', 'target_word_count'],
      ['当前世界观', 'world'],
      ['创作统计', 'stats'],
    ].map(([label, key]) => button(label, () => {
      if (key === 'world') return openWorldParameterDialog(world);
      if (key === 'stats') {
        return overviewParameterDialog('创作统计', stats ? element('div', {class: 'stat-grid stat-grid-dialog'},
          statCard('已创作正文总字数', stats.total_words),
          statCard('已完成正文章节', stats.completed_chapters),
          statCard('已创作分卷大纲', stats.outline_volumes),
          statCard('全书预期字数', stats.target_word_count)) : muted('统计尚未读取完成。'));
      }
      const value = key === 'public' ? (project.is_public ? '已发布到公共书架' : '未发布')
        : key === 'status' ? (statusNames[project.status] || '未知状态')
        : key === 'target_word_count' ? (project.target_word_count ? `${Number(project.target_word_count).toLocaleString()} 字` : '未设置')
        : key === 'target_length' ? project.target_length
        : key === 'genre' ? project.genre
        : key === 'tone' ? project.tone
        : key === 'setting' ? project.setting
        : key === 'premise' ? project.premise
        : key === 'protagonist_goal' ? project.protagonist_goal : '';
      overviewParameterDialog(label, stack(prose(value || '未设置')));
    }, 'secondary'))));
  const routePanel = panel('创作路线', stack(
    element('ol', {class: 'steps'}, steps.map(([name, hint], index) => element('li', {},
      element('span', {class: 'step-number'}, String(index + 1)),
      element('div', {}, element('strong', {}, name), element('p', {}, hint))))),
    button(state.outlines.length ? '查看大纲 →' : '去创作工作台生成大纲 →',
      () => state.outlines.length ? void activate('outline') : void openWorkshop(), 'primary',
      !world && !state.outlines.length)));
  const page = Math.min(3, Math.max(1, Number(state.overviewPage) || 1));
  const change = next => { state.overviewPage = next; render(); };
  if (page === 1) return stack(statsPanel, localPaging(1, 3, change));
  if (page === 2) return stack(parameters, preferencesPanel(), localPaging(2, 3, change));
  return stack(element('div', {class: 'overview-route'}, routePanel), localPaging(3, 3, change));
}

function renderToplineAction() {
  const slot = $('topline-action');
  if (state.screen === 'templates') {
    slot.hidden = false;
    slot.replaceChildren(characterTemplateStats());
    return;
  }
  if (state.screen === 'plot-templates') {
    slot.hidden = false;
    slot.replaceChildren(plotTemplateStats());
    return;
  }
  if (state.screen === 'world-templates') {
    slot.hidden = false;
    slot.replaceChildren(worldTemplateStats());
    return;
  }
  if (state.screen === 'faction-templates') {
    slot.hidden = false;
    slot.replaceChildren(factionTemplateStats());
    return;
  }
  // 批量生成属于整本书的操作，放在顶部工具条，不挤进单章的操作行。
  const onChapters = state.screen === 'project' && state.tab === 'chapters';
  const batch = onChapters
    ? mutationButton('批量生成正文', batchDraftDialog, 'primary', state.busy || state.worlds.length !== 1)
    : null;
  // 全书文风基准同样是整本书的操作：生成后所有正文都按它对齐语感。
  const style = onChapters
    ? mutationButton(hasStyleBaseline() ? '文风基准 ✓' : '生成文风基准', styleBaselineDialog, 'secondary',
      state.busy || state.worlds.length !== 1)
    : null;
  const health = onChapters ? button('全书体检', () => activate('health'), 'secondary', state.busy) : null;
  slot.hidden = !batch;
  slot.replaceChildren(...[health, style, batch].filter(Boolean));
}

function hasStyleBaseline() {
  const baseline = state.project?.style_baseline;
  return Boolean(baseline && (baseline.fingerprint || (baseline.samples || []).length));
}

function styleBaselineDialog() {
  const baseline = state.project?.style_baseline || {};
  const lines = [];
  if (baseline.fingerprint) lines.push(`文风指纹：${baseline.fingerprint}`);
  if ((baseline.samples || []).length) lines.push(`基准段落 ${baseline.samples.length} 段`);
  if ((baseline.calibration || []).length) lines.push(`已用第 1 章校准 ${baseline.calibration.length} 段`);
  if ((baseline.negative_list || []).length) lines.push(`负面清单：${baseline.negative_list.join('；')}`);
  openAction({
    title: '全书文风基准',
    description: (lines.length ? `${lines.join('\n')}\n\n` : '还没有文风基准。')
      + '文风基准会写进每次正文生成的提示词，用来稳定语感、句长与叙述距离；第 1 章定稿后会自动回填校准段落。',
    submit: hasStyleBaseline() ? '按现有资料重新生成' : '后台生成文风基准',
    fields: [noteField],
    useModel: true,
    taskPath: `/writing/projects/${state.project.id}/style-baseline/tasks`,
  });
}

let renderedWorkspaceKey = '';
let pendingWorkspaceScroll = null;

function render() {
  const workspace = $('workspace');
  const scrollKey = state.screen === 'project' && state.project
    ? `${state.project.id}:${state.tab || ''}` : '';
  const currentTop = workspace ? workspace.scrollTop : 0;
  const samePage = scrollKey && scrollKey === renderedWorkspaceKey;
  const restoreTarget = samePage ? (pendingWorkspaceScroll ?? currentTop) : null;
  const chapterListTop = samePage
    ? (document.querySelector('.chapter-list')?.scrollTop ?? null) : null;
  renderView();
  syncBrowserRoute();
  if (!workspace || !scrollKey) {
    renderedWorkspaceKey = '';
    pendingWorkspaceScroll = null;
    return;
  }
  const nextKey = `${state.project?.id || ''}:${state.tab || ''}`;
  if (nextKey === scrollKey) {
    const max = Math.max(0, workspace.scrollHeight - workspace.clientHeight);
    const wanted = restoreTarget ?? 0;
    workspace.scrollTop = Math.min(wanted, max);
    pendingWorkspaceScroll = wanted > max ? wanted : null;
    if (chapterListTop != null) {
      const list = document.querySelector('.chapter-list');
      if (list) {
        const listMax = Math.max(0, list.scrollHeight - list.clientHeight);
        list.scrollTop = Math.min(chapterListTop, listMax);
      }
    }
  } else {
    pendingWorkspaceScroll = null;
  }
  renderedWorkspaceKey = nextKey;
}

function renderView() {
  const taskScreen = ['tasks', 'approvals'].includes(state.screen);
  renderProjectNavigation();
  $('workspace').classList.toggle('task-workspace', taskScreen);
  $('workspace').classList.toggle('project-workspace', state.screen === 'project' && Boolean(state.project));
  const topline = $('workspace').querySelector('.topline');
  topline.hidden = taskScreen || state.screen === 'new-novel' || (state.screen === 'project' && !state.project);
  const pageTitles = {overview: '作品概览', workshop: '创作工作台', characters: '角色档案', outline: '章节大纲', chapters: '正文创作', consistency: '一致性核对', health: '全书体检', bookconsistency: '全书一致性', humanize: 'AI 消痕', reader: '读者评审团', foreshadows: '伏笔档案', misc: '杂记'};
  $('topline-title').textContent = state.screen === 'new-novel' ? '新建小说' : state.screen === 'faction-templates' ? '势力模板' : state.screen === 'world-templates' ? '世界观模板' : state.screen === 'plot-templates' ? '剧情模板' : state.screen === 'templates' ? '角色模板库' : state.screen === 'project' ?
    (state.project ? (pageTitles[state.tab] || '创作空间') : '项目书架') : state.screen === 'trends' ? '文件选题' : state.screen === 'document-report' ? '历史选题' : state.screen === 'setting-report' ? '设定补全' : state.screen === 'workshop' ? '创作工作台' : state.screen === 'approvals' ? '审批中心' : state.screen === 'trash' ? '回收站' : '任务进度';
  $('topline-back').hidden = state.screen !== 'project' || !state.project || state.tab === 'overview';
  // 快捷入口只对打开的作品有意义，书架页隐藏。
  $('workspace').querySelector('.topline-quick').hidden = !(state.screen === 'project' && state.project);
  document.querySelectorAll('[data-quick-tab]').forEach(item => {
    item.setAttribute('aria-current', state.screen === 'project' && state.tab === item.dataset.quickTab ? 'page' : 'false');
  });
  renderToplineAction();
  topline.querySelector('.topline-note').textContent = state.screen === 'project' ?
    (state.project?.title || '从设定到正文') : '墨间 · 小说工作台';
  view.hidden = state.screen === 'progress';
  $('task-progress-page').hidden = state.screen !== 'progress';
  renderJobSummary();
  if (state.screen === 'progress') {
    if (consistencyProgress) renderTaskResult(consistencyProgress.job, consistencyProgress.result);
    return;
  }
  if (state.screen === 'approvals') {
    view.replaceChildren(approvalsView());
    return;
  }
  if (state.screen === 'tasks') {
    view.replaceChildren(taskCenterView());
    return;
  }
  if (state.screen === 'trash') {
    view.replaceChildren(trashView());
    return;
  }
  if (state.screen === 'trends') {
    view.replaceChildren(trendsView());
    return;
  }
  if (state.screen === 'document-report') {
    view.replaceChildren(documentReportView());
    return;
  }
  if (state.screen === 'setting-report') {
    view.replaceChildren(settingReportView());
    return;
  }
  if (state.screen === 'new-novel') {
    view.replaceChildren(newNovelView());
    return;
  }
  if (state.screen === 'templates') {
    view.replaceChildren(characterTemplateView());
    return;
  }
  if (state.screen === 'plot-templates') {
    view.replaceChildren(plotTemplateView());
    return;
  }
  if (state.screen === 'world-templates') {
    view.replaceChildren(worldTemplateLibraryPage());
    return;
  }
  if (state.screen === 'faction-templates') {
    view.replaceChildren(factionTemplateLibraryPage());
    return;
  }
  if (state.screen === 'project' && state.tab === 'workshop') {
    view.replaceChildren(workshopView());
    return;
  }
  view.setAttribute('aria-busy', String(Boolean(state.projectLoading)));
  if (!state.project) {
    view.replaceChildren(libraryView());
    return;
  }
  let content;
  if (state.projectLoading) content = empty('正在读取项目', '正在加载世界观和大纲。');
  else if (state.projectError) content = empty('项目读取失败', state.projectError,
    button('重试', () => openProject(state.project.id)));
  else if (state.tab === 'outline') content = outlineView();
  else if (state.tab === 'chapters') content = chapterView();
  else if (state.tab === 'health') content = healthPage();
  else if (state.tab === 'bookconsistency') content = bookConsistencyView();
  else if (state.tab === 'humanize') content = humanizePage();
  else if (state.tab === 'reader') content = readerPanelView();
  else if (state.tab === 'characters') content = characterView();
  else if (state.tab === 'consistency') content = consistencyView();
  else if (state.tab === 'foreshadows') content = foreshadowView();
  else if (state.tab === 'misc') content = miscView();
  else content = overview();
  view.replaceChildren(...[state.tab === 'overview' && (Number(state.overviewPage) || 1) === 1
    ? hero(state.project, false) : null, content].filter(Boolean));
}

async function activate(tab) {
  if (tab === 'workshop') { await openWorkshop(); return; }
  if (tab === 'overview') state.overviewPage = 1;
  state.tab = tab;
  render();
  if (state.projectLoading || state.projectError) return;
  if (['foreshadows', 'misc'].includes(tab)) await loadStoryVolumes();
  // 正文与核对要显示/匹配章节所属分卷，先把分卷索引取齐。
  if (['chapters', 'consistency'].includes(tab) && !state.volumeIndex) {
    await ensureVolumeIndex();
    render();
  }
  if (tab === 'outline' && !state.outline && state.outlines[0]) await loadOutline(state.outlines[0].id);
  if (tab === 'chapters' && !state.page && !state.chapterLoading) await loadChapters();
  if (tab === 'health' && !state.healthReport && !state.healthLoading) await loadHealthReport();
  if (tab === 'bookconsistency' && !state.bookConsistency && !state.bookConsistencyLoading) await loadBookConsistency();
  if (tab === 'humanize' && !state.humanizeRows && !state.humanizeLoading) await loadHumanizeScan();
  if (tab === 'reader' && !state.readerReport && !state.readerLoading) await loadReaderPanel();
  if (tab === 'characters' && !state.characterLoading) await loadCharacters();
  if (tab === 'consistency' && !state.consistencyPage && !state.consistencyLoading) await loadConsistencyChapters();
  if (tab === 'foreshadows' && !state.foreshadowLoading) await loadForeshadows(state.foreshadowPage?.page || 1);
  if (tab === 'foreshadows') void loadFacts();
  if (tab === 'misc' && !state.miscLoading) await loadMisc(state.miscPage?.page || 1);
}

async function loadEntityReviews(projectId) {
  if (!projectId || state.entityReviewsLoading) return;
  state.entityReviewsLoading = true;
  try {
    const data = await api(`/writing/projects/${projectId}/entity-reviews`, {filters: {status: 'pending'}});
    state.entityReviews = data.items || [];
    state.entityCharacters = data.characters || [];
    state.entityFactions = data.factions || [];
  } catch (error) {
    state.entityReviews = [];
    notify(`新角色/势力审核记录读取失败：${error.message}`, 'error');
  } finally {
    state.entityReviewsLoading = false;
    if (state.screen === 'project' && state.tab === 'consistency') render();
    if (state.screen === 'progress' && consistencyProgress) {
      renderTaskResult(consistencyProgress.job, consistencyProgress.result);
    }
  }
}

async function approveEntityReview(review) {
  try {
    const result = await post(`/writing/projects/${review.project_id}/entity-reviews/${review.id}/approve`, {});
    notify(result.reused ? `已关联现有${result.entity_type === 'character' ? '角色' : '势力'}。` : '已审核通过并写入档案。');
    state.entityReviews = null;
    await loadEntityReviews(review.project_id);
  } catch (error) {
    notify(`审核失败：${error.message}`, 'error');
  }
}

async function rejectEntityReview(review) {
  try {
    await post(`/writing/projects/${review.project_id}/entity-reviews/${review.id}/reject`, {});
    notify('已忽略该新角色/势力。');
    state.entityReviews = null;
    await loadEntityReviews(review.project_id);
  } catch (error) {
    notify(`忽略失败：${error.message}`, 'error');
  }
}

async function replaceEntityReview(review, select) {
  const existingId = Number(select.value);
  if (!existingId) {
    notify('请先选择一个现有角色/势力。', 'error');
    return;
  }
  try {
    const job = await post(`/writing/projects/${review.project_id}/entity-reviews/${review.id}/replace/tasks`,
      {existing_id: existingId, ...(state.modelChoice ? {model: state.modelChoice} : {})});
    state.entityReviews = null;
    recordJob(job);
    void openProgress(job.id);
  } catch (error) {
    notify(`提交重写失败：${error.message}`, 'error');
  }
}
async function loadConsistencyChapters(offset = 0) {
  const token = key('consistency');
  if (!state.volumeIndex) void ensureVolumeIndex().then(() => render());
  state.consistencyLoading = true;
  state.consistencyError = null;
  render();
  try {
    const page = await api('/chapters', {filters: {project_id: state.project.id, limit: pageSize, offset}});
    if (current('consistency', token)) state.consistencyPage = page;
  } catch (error) {
    if (current('consistency', token)) state.consistencyError = error.message;
  } finally {
    if (current('consistency', token)) { state.consistencyLoading = false; render(); }
  }
}

function selectConsistencyChapter(row, selected) {
  if (selected && state.consistencySelection.size >= 20 && !state.consistencySelection.has(row.id)) {
    notify('每次最多核对 20 章，请分批选择。', 'error');
  } else if (selected) state.consistencySelection.set(row.id, {id: row.id, chapter_number: row.chapter_number, title: row.title, volume_id: row.volume_id});
  else state.consistencySelection.delete(row.id);
  render();
}

function consistencyView() {
  const page = state.consistencyPage;
  const selected = [...state.consistencySelection.values()].sort((a, b) => a.chapter_number - b.chapter_number);
  const match = consistencyOutlineMatch(selected);
  const controls = panel('一致性核对智能体', stack(
    muted('多选章节，系统按章节所属分卷自动匹配对应大纲，再读取人物档案、人物关系及相关设定，逐项对照正文。每个问题必须有档案与正文原文依据，资料不足时说明限制。'),
    actions(
      button(`核对所选章节（${selected.length}）`, consistencyDialog, 'primary',
        state.busy || !selected.length || match.mixed || !state.outlines.length || state.worlds.length !== 1),
      button('清空选择', () => { state.consistencySelection.clear(); render(); }, 'secondary', !selected.length),
      button('刷新章节', () => loadConsistencyChapters(page?.offset || 0), 'secondary', state.consistencyLoading)),
    muted('最多选择 20 章、正文合计 120000 字符；可跨页勾选，翻页保留选择。只核对所选范围，报告基于读取时的资料。'),
    muted('所选章节若包含伏笔回收，系统会额外读取对应预埋章节做双重核对，辅助章节不计入核对范围。'),
    selected.length ? muted(`已选：${selected.map(row => `第 ${row.chapter_number} 章`).join('、')}`) : null,
    match.label ? muted(match.label) : null,
    match.mixed ? muted('请只选择同一大纲版本分卷下的章节。') : null,
    !state.outlines.length ? muted('请先生成大纲。') : null,
    state.worlds.length !== 1 ? muted('请先设置唯一的当前世界观。') : null));
  let directory;
  if (state.consistencyError) directory = empty('章节读取失败', state.consistencyError, button('重试', () => loadConsistencyChapters(page?.offset || 0)));
  else if (!page) directory = muted('正在读取章节…');
  else directory = panel('选择核对章节', stack(
    actions(button('勾选本页有正文的章节', () => {
      const candidates = page.items.filter(row => row.content.trim());
      const count = new Set([...state.consistencySelection.keys(), ...candidates.map(row => row.id)]).size;
      if (count > 20) { notify('勾选后将超过 20 章，请逐章选择或先清空选择。', 'error'); return; }
      for (const row of candidates) state.consistencySelection.set(row.id, {id: row.id, chapter_number: row.chapter_number, title: row.title, volume_id: row.volume_id});
      render();
    }, 'secondary', state.consistencyLoading || !page.items.some(row => row.content.trim()))),
    element('div', {class: 'compact-select-grid'}, ...page.items.map(row => element('label', {class: 'consistency-chapter'},
      element('input', {type: 'checkbox', checked: state.consistencySelection.has(row.id), disabled: !row.content.trim() || state.consistencyLoading,
        'data-chapter-id': row.id, change: (event) => selectConsistencyChapter(row, event.target.checked)}),
      element('span', {}, element('strong', {}, `第 ${row.chapter_number} 章 · ${row.title || '未命名'}`),
        muted(row.content.trim() ? `${statusNames[row.status] || '未知状态'} · ${row.word_count} 字` : '尚无正文，暂不可核对'))))),
    !page.items.length ? muted('还没有章节，请先规划章节并完成正文。') : null,
    page.offset || page.has_more ? element('div', {class: 'paging'},
      button('上一页', () => loadConsistencyChapters(page.offset - pageSize), 'secondary', !page.offset || state.consistencyLoading),
      `第 ${Math.floor(page.offset / pageSize) + 1} 页`,
      button('下一页', () => loadConsistencyChapters(page.offset + pageSize), 'secondary', !page.has_more || state.consistencyLoading)) : null));
  if (state.consistencyReport && state.entityReviews === null && !state.entityReviewsLoading) {
    void loadEntityReviews(state.project.id);
  }
  return stack(controls, directory, state.consistencyReport ? consistencySummaryView(state.consistencyReport) : null);
}

function consistencySummaryView(report) {
  const verdicts = {consistent: '核对范围未发现明确偏移', drifted: '发现偏移，建议修正', insufficient: '资料不足，暂无法完整判断'};
  return panel('核对结果', stack(
    prose(verdicts[report.verdict] || '核对完成'),
    element('div', {class: 'hero-meta'}, pill(`问题 ${report.issues.length} 项`),
      pill(`核对章节 ${report.chapters?.length || 0} 章`), pill(report.verdict === 'consistent' ? '一致' : '需关注', report.verdict !== 'consistent')),
    actions(button('查看完整报告', () => overviewParameterDialog('一致性核对报告', consistencyReportView(report)), 'primary'))));
}

async function adoptConsistencyIssues(report, indexes) {
  const chosen = [...new Set(indexes)].filter(index => Number.isInteger(index)).sort((left, right) => left - right);
  if (!chosen.length || state.busy) return;
  if (!report.job_id) {
    notify('请从任务中心打开已完成的核对报告后再采纳。', 'error');
    return;
  }
  const chapterIds = new Set();
  for (const index of chosen) {
    for (const entry of report.issues[index]?.evidence || []) chapterIds.add(entry.chapter_id);
  }
  const chapters = report.chapters.filter(row => chapterIds.has(row.chapter_id));
  if (!window.confirm(`将按 ${chosen.length} 条意见修复${chapters.map(row => `第 ${row.chapter_number} 章 · ${row.title}`).join('、')}，完成后替换正文并保存为草稿；核对后正文如有变动会停止。`)) return;
  setBusy('正在提交批量修复…');
  try {
    const repairUrl = `/writing/projects/${report.project_id}/consistency/${report.job_id}/repairs/tasks`;
    const repairBody = {issue_indexes: chosen};
    lastRepairRequest = {url: repairUrl, body: repairBody};
    const job = await post(`/writing/projects/${report.project_id}/consistency/${report.job_id}/repairs/tasks`,
      {issue_indexes: chosen});
    for (const index of chosen) {
      const issue = report.issues[index];
      if (issue) Object.assign(issue, {repair_status: 'running', repair_job_id: job.id});
    }
    state.consistencySelectedIssues.clear();
    recordJob(job);
    void openProgress(job.id);
  } catch (error) {
    notify(`提交失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function entityReviewPanel(report) {
  if (state.entityReviews === null) return panel('新角色/势力待审核', muted('正在读取待审核记录…'));
  if (!state.entityReviews.length) return null;
  const types = {character: '新角色', faction: '新势力'};
  return panel(`新角色/势力待审核（${state.entityReviews.length}）`, stack(
    muted('一致性核对发现的新角色/势力会自动写入正式档案；这里仅保留写入失败或缺少当前世界观的待审核记录。也可以选择现有角色/势力，重写本章修正称呼与关系。'),
    ...state.entityReviews.map(review => {
      const options = review.entity_type === 'character' ? state.entityCharacters : state.entityFactions;
      const select = element('select', {}, [
        element('option', {value: ''}, `选择现有${review.entity_type === 'character' ? '角色' : '势力'}`),
        ...options.map(item => element('option', {value: item.id},
          `${item.name}${item.role ? ` · ${item.role}` : item.faction_type ? ` · ${item.faction_type}` : ''}`)),
      ]);
      const chapter = report.chapters?.find(row => row.chapter_id === review.chapter_id);
      const details = review.details || {};
      return element('section', {class: 'report-issue'},
        element('div', {class: 'hero-meta'}, pill(types[review.entity_type] || '新实体'), pill('待审核', true),
          chapter ? pill(`第 ${chapter.chapter_number} 章`) : null),
        element('h3', {}, review.name),
        details.summary ? prose(details.summary) : null,
        review.entity_type === 'character'
          ? muted([details.role, details.faction_name].filter(Boolean).join(' · '))
          : muted([details.faction_type, details.alignment, details.behavior, details.goal].filter(Boolean).join(' · ')),
        ...(review.evidence || []).map(item => element('blockquote',
          {class: 'prose consistency-quote'}, item.quote)),
        element('label', {class: 'control'},
          `或改用现有${review.entity_type === 'character' ? '角色' : '势力'}`, select),
        actions(
          button('审核通过并新增', () => approveEntityReview(review), 'primary'),
          button(`用所选现有${review.entity_type === 'character' ? '角色' : '势力'}重写本章`,
            () => replaceEntityReview(review, select), 'secondary', !options.length),
          button('忽略', () => rejectEntityReview(review), 'secondary')));
    })));
}

function consistencyReportView(report) {
  const verdicts = {consistent: '核对范围未发现明确偏移', drifted: '发现偏移，建议修正', insufficient: '资料不足，暂无法完整判断'};
  const categories = {plot: '剧情偏移', character: '人物偏移', world: '设定冲突', continuity: '章节衔接'};
  const kinds = {project: '小说设定', outline: '大纲', volume: '分卷', plot_beat: '剧情节点', character: '人物档案',
    character_relationship: '人物关系', volume_character: '本卷戏份', world: '世界观', region: '地域档案',
    power_system: '力量体系', power_rank: '力量等级', cheat_system: '金手指设定', faction: '势力档案', foreshadow: '伏笔', chapter: '章节'};
  const fieldLabels = {content: '正文', summary: '概要', personality: '性格', background: '背景', goal: '目标', motivation: '动机',
    weakness: '弱点', character_arc: '成长弧线', abilities: '能力', rules: '规则', history: '历史', cultures: '文化', category: '类型', status: '状态', details: '详细内容',
    central_conflict: '核心冲突', themes: '主题', protagonist_goal: '主角目标', main_conflict: '主要冲突', climax: '高潮', ending_hook: '结尾悬念', foreshadowing: '伏笔',
    scenes: '戏份安排', relationship_type: '关系类型', description: '描述', limitations: '限制', capabilities: '能力范围',
    growth_rules: '成长规则', breakthrough_condition: '突破条件', source: '力量来源', functions: '功能', costs: '代价',
    growth_path: '成长路径', story_secret: '剧情秘密', relationships: '势力关系', territory: '领地', status: '人物状态'};
  const key = report.job_id || 'report';
  if (state.consistencyReportKey !== key) {
    state.consistencyReportKey = key;
    state.consistencyIssuePage = 1;
    state.consistencySelectedIssues = new Set();
    state.consistencyShowReport = false;
    state.entityReviews = null;
  }
  if (state.entityReviews === null && !state.entityReviewsLoading) {
    const projectId = state.screen === 'progress' ? report.project_id : (state.project?.id || report.project_id);
    void loadEntityReviews(projectId);
  }
  const issues = report.issues || [];
  const selected = state.consistencySelectedIssues;
  for (const index of [...selected]) if (index >= issues.length) selected.delete(index);
  const root = element('div');
  const editableIndexes = issues.map((issue, index) => index)
    .filter(index => !['running', 'completed'].includes(issues[index].repair_status));
  const paint = () => {
    const total = Math.max(1, issues.length);
    const page = Math.min(Math.max(1, state.consistencyIssuePage || 1), total);
    state.consistencyIssuePage = page;
    const pageIndex = page - 1;
    const issue = issues[pageIndex];
    const chosen = editableIndexes.filter(index => selected.has(index));
    const selectBox = issue ? element('label', {class: 'task-select-box', title: '选择这条问题后批量采纳'},
      element('input', {type: 'checkbox', checked: selected.has(pageIndex),
        disabled: ['running', 'completed'].includes(issue.repair_status),
        'aria-label': `选择第 ${page} 条问题`, change: event => {
          if (event.target.checked) selected.add(pageIndex);
          else selected.delete(pageIndex);
          paint();
        }})) : null;
    const issueActions = issue && report.job_id ? actions(
      button('编辑修复意见', () => consistencySuggestionDialog(report, pageIndex), 'secondary',
        state.busy || ['running', 'completed'].includes(issue.repair_status)),
      button(['running', 'completed'].includes(issue.repair_status) ?
        (issue.repair_status === 'completed' ? '已修复' : '修复中') :
        issue.repair_status === 'failed' ? '重试修复' : '采纳并修复',
      () => consistencySuggestionDialog(report, pageIndex, true), 'primary',
      state.busy || ['running', 'completed'].includes(issue.repair_status)),
      issue.repair_job_id ? button('查看修复进度', () => openProgress(issue.repair_job_id)) : null) : null;
    const bulkBar = issues.length ? actions(
      muted(`已选择 ${chosen.length} 条问题`),
      button('全选所有问题', () => {
        editableIndexes.forEach(index => selected.add(index));
        paint();
      }, 'secondary', !editableIndexes.length),
      button('清空选择', () => { selected.clear(); paint(); }, 'secondary', !selected.size),
      button(`采纳所选（${chosen.length}）`, () => adoptConsistencyIssues(report, chosen), 'primary',
        !chosen.length || state.busy),
      button('一键采纳全部', () => adoptConsistencyIssues(report, editableIndexes), 'primary',
        !editableIndexes.length || state.busy)) : null;
    const issueCard = issue ? element('section', {class: 'report-issue'},
      actions(selectBox, pill(categories[issue.category] || '其他问题'), pill(issue.severity === 'major' ? '主要问题' : '细节建议', true)),
      element('h3', {}, issue.title),
      ...issue.evidence.map(evidence => {
        const chapter = report.chapters.find(row => row.chapter_id === evidence.chapter_id);
        return stack(muted(`章节依据 · 第 ${chapter.chapter_number} 章 · ${chapter.title}`),
          element('blockquote', {class: 'prose consistency-quote'}, evidence.quote));
      }),
      muted(`对照依据 · ${kinds[issue.basis.kind] || '对照资料'} · ${report.references.find(row => row.kind === issue.basis.kind && row.record_id === issue.basis.record_id)?.label || ''} · ${fieldLabels[issue.basis.field] || '相关字段'}`),
      element('blockquote', {class: 'prose consistency-quote'}, issue.basis.quote),
      prose(`偏移说明：${issue.explanation}`), prose(`修复意见：${issue.suggestion}`),
      issueActions,
      issue.repair_status === 'failed' ? muted('修复未完成，可查看进度中的原因，调整意见后重试。') : null) :
      muted('未发现需要修复的问题。');
    root.replaceChildren(panel('一致性核对报告', stack(
      actions(button(state.consistencyShowReport ? '收起核对报告' : '查看核对报告', () => {
        state.consistencyShowReport = !state.consistencyShowReport;
        paint();
      }, 'secondary'),
      issues.length ? muted('可逐条查看问题，勾选后批量采纳，或一键采纳全部。') : null),
      state.consistencyShowReport ? stack(
        prose(report.summary),
        muted(`对照大纲 v${report.outline_version} · 读取时间：${new Date(report.checked_at).toLocaleString()}`),
        muted(`核对范围：${report.chapters.map(row => `第 ${row.chapter_number} 章 · ${row.title}`).join('、')}`),
        report.entity_auto_approved ? muted(`本次已将 ${report.entity_auto_approved} 个正文新角色/势力自动写入档案。`) : null,
        report.entity_pending ? muted(`仍有 ${report.entity_pending} 个新角色/势力需要人工确认。`) : null,
        report.reference_materials?.length ? details(['已读取的对照档案', report.reference_materials
          .map(row => `${kinds[row.kind] || '对照资料'} · ${row.label}`).join('\n')]) : null,
        report.limitations.length ? details(['核对范围与限制', report.limitations.join('\n')]) : null) : null,
      issues.length ? element('nav', {class: 'consistency-issue-nav', 'aria-label': '问题列表'},
        ...issues.map((row, index) => element('button', {type: 'button',
          class: 'button secondary consistency-issue-button',
          'aria-pressed': String(index === pageIndex),
          click: () => { state.consistencyIssuePage = index + 1; paint(); }}, `${index + 1}`))) : null,
      bulkBar,
      issueCard,
      issues.length > 1 ? element('nav', {class: 'paging consistency-issue-paging'},
        button('上一条', () => { state.consistencyIssuePage = page - 1; paint(); }, 'secondary', page === 1),
        element('span', {'aria-current': 'page'}, `第 ${page} / ${total} 条问题`),
        button('下一条', () => { state.consistencyIssuePage = page + 1; paint(); }, 'secondary', page === total)) : null,
    ), issues.length ? `共 ${issues.length} 条问题，每页 1 条。` : '未发现需要修复的问题。',
    pill(verdicts[report.verdict] || '核对完成', report.verdict !== 'consistent')));
  };
  paint();
  const entityPanel = entityReviewPanel(report);
  if (entityPanel) root.append(entityPanel);
  return root;
}

function trendReportView(report) {
  const cards = report.ideas.map((idea, index) => panel(idea.title, stack(
    element('div', {class: 'hero-meta'}, pill(idea.genre), pill(idea.length), pill(idea.tone)),
    details(['一句话梗概', idea.premise], ['话题点', idea.discussion_hook], ['时代背景', idea.setting],
      ['力量体系', idea.power_system], ['金手指', idea.cheat], ['主角设定', idea.protagonist],
      ['主角目标', idea.goal], ['核心冲突', idea.core_conflict]),
    element('h3', {}, '卖点'),
    element('ol', {class: 'numbered'}, idea.selling_points.map(point => element('li', {}, point))),
    idea.reference_topics.length ? stack(element('h3', {}, '参考来源'),
      element('ol', {class: 'numbered'}, idea.reference_topics.map(topic => element('li', {}, topic)))) :
      muted('本次分析没有引用具体作品或文件。'),
    idea.risks ? muted(`风险提示：${idea.risks}`) : null,
    actions(button('用此题材新建小说', () => startFromTrend(idea), 'primary'))),
  `推荐 ${index + 1}`));
  return stack(panel('选题推荐', stack(
    report.requirement_summary ? stack(element('h3', {}, '选题要求解读'), prose(report.requirement_summary), rule()) : null,
    prose(report.overview),
    details(['本次参考来源', report.topics.join('\n')]),
    report.record_id ? muted('已保存到选题历史，可在「文件选题」页再次查看。') : null,
    muted(`生成时间：${new Date(report.generated_at).toLocaleString()}${report.sources?.length ? ` · 来源：${report.sources.join('、')}` : ''}`)),
  '选一条进入世界观模板，按模板新建小说。'), ...cards);
}

// 选题方案 → 世界观模板字段：能直接对上的先填好，剩下的交给 AI 拆解补空。
function wordCountFromLabel(label) {
  const text = String(label || '');
  const range = text.match(/(\d+(?:\.\d+)?)\s*[-—~至到]\s*(\d+(?:\.\d+)?)\s*万/);
  if (range) return Math.round((Number(range[1]) + Number(range[2])) / 2 * 10000 / 1000) * 1000;
  const single = text.match(/(\d+(?:\.\d+)?)\s*(万|w|W|千)?/);
  if (!single) return 0;
  const unit = single[2];
  const value = Number(single[1]);
  if (!Number.isFinite(value) || value <= 0) return 0;
  return Math.round((unit === '万' || unit === 'w' || unit === 'W' ? value * 10000 : value) / 1000) * 1000;
}

function trendTemplateDraft(idea) {
  const draft = {
    core_concept: idea.premise || '',
    special_feature: idea.cheat || idea.discussion_hook || '',
    genre: idea.genre || '',
    tone: idea.tone || '',
    era: idea.setting || '',
    power_core: idea.power_system || '',
  };
  const target = wordCountFromLabel(idea.length);
  if (target) draft.target_word_count = target;
  return draft;
}

function trendIdeaText(idea) {
  const lines = [
    ['书名', idea.title], ['类型', idea.genre], ['篇幅', idea.length], ['基调', idea.tone],
    ['一句话梗概', idea.premise], ['时代背景', idea.setting], ['力量体系', idea.power_system],
    ['金手指', idea.cheat], ['主角设定', idea.protagonist], ['主角目标', idea.goal],
    ['核心冲突', idea.core_conflict], ['话题点', idea.discussion_hook],
    ['卖点', Array.isArray(idea.selling_points) ? idea.selling_points.join('；') : idea.selling_points],
  ];
  return lines.filter(([, value]) => value && String(value).trim())
    .map(([label, value]) => `${label}：${value}`).join('\n');
}

async function enrichTrendTemplate(idea) {
  const token = worldTemplateEnrichToken;
  worldTemplateEnriching = true;
  renderWorldTemplateDialog();
  try {
    const job = await post('/novel-assistant/world-template/parse/tasks',
      {text: trendIdeaText(idea), ...(state.modelChoice ? {model: state.modelChoice} : {})});
    recordJob(job);
    const detail = await waitForTemplateJob(job.id);
    if (token !== worldTemplateEnrichToken) return;
    const template = detail.result?.template;
    if (!template) return;
    let merged = 0;
    for (const [key, value] of Object.entries(template)) {
      if (value == null) continue;
      const text = String(value).trim();
      if (!text || String(worldTemplateDraft[key] ?? '').trim()) continue;
      worldTemplateDraft[key] = key === 'target_word_count' ? Number(text) || 0 : text;
      merged += 1;
    }
    if (merged) notify(`已按选题补全 ${merged} 个模板字段，请核对后生成小说。`);
  } catch (error) {
    notify(`选题拆解未能完成：${error.message}；可先检查已填字段或手动补充。`, 'error', 6000);
  } finally {
    if (token === worldTemplateEnrichToken) {
      worldTemplateEnriching = false;
      renderWorldTemplateDialog();
    }
  }
}

function startFromTrend(idea) {
  openWorldTemplateDialog(trendTemplateDraft(idea), null, {
    title: idea.title || '',
    source: `来自选题「${idea.title || '未命名'}」：已按推荐方案拆解到模板字段，核对后再生成小说。`,
  });
  void enrichTrendTemplate(idea);
}

function consistencySuggestionDialog(report, index, adopt = false) {
  const issue = report.issues[index];
  const chapterIds = new Set(issue.evidence.map(row => row.chapter_id));
  const chapters = report.chapters.filter(row => chapterIds.has(row.chapter_id));
  const path = `/writing/projects/${report.project_id}/consistency/${report.job_id}/issues/${index}`;
  openAction({title: adopt ? '采纳并修复章节' : '编辑修复意见',
    description: adopt ? `将按下方意见修复${chapters.map(row => `第 ${row.chapter_number} 章 · ${row.title}`).join('、')}，完成后替换正文并保存为草稿。核对后正文如有变动，需重新核对。` :
      '保存后可再次编辑；点击「采纳并修复」才会修改对应章节正文。',
    submit: adopt ? '采纳并开始修复' : '保存修复意见',
    fields: [{name: 'suggestion', label: '修复意见', type: 'textarea', value: issue.suggestion, rows: 7, maxlength: 4000, required: true}],
    useModel: adopt,
    send: data => {
      if (adopt) lastRepairRequest = {url: `${path}/repair/tasks`, body: data};
      return adopt ? post(`${path}/repair/tasks`, data) : api(path, {method: 'PATCH', data});
    },
    success: () => adopt ? '已采纳修复意见，正在后台修复对应章节。' : '修复意见已保存。',
    after: async receipt => {
      if (adopt) {
        issue.suggestion = $('action-fields').querySelector('[name="suggestion"]').value.trim();
        issue.repair_job_id = receipt.id;
        issue.repair_status = receipt.status;
        recordJob(receipt);
      } else Object.assign(issue, receipt);
      if (state.screen === 'progress' && progressId === report.job_id) {
        renderTaskResult(jobList.find(job => job.id === report.job_id) || {kind: 'consistency', project_id: report.project_id}, report);
      }
    }});
}

async function loadCharacters() {
  const token = key('characters');
  const projectId = state.project.id;
  state.characterLoading = true;
  state.characterError = null;
  render();
  try {
    const outlineId = state.characterOutlineId || state.outlines[0]?.id;
    const worldId = state.worlds[0]?.id;
    const [rows, profiles, progress, factions] = await Promise.all([
      allRows('/characters', {project_id: projectId}),
      outlineId ? api(`/writing/projects/${projectId}/character-profiles`, {filters: {outline_id: outlineId}}) : Promise.resolve({items: []}),
      api(`/writing/projects/${projectId}/character-progress`),
      worldId ? allRows('/factions', {world_id: worldId}) : Promise.resolve([]),
    ]);
    const relationshipsByCharacter = await Promise.all(rows.map(row =>
      allRows('/character-relationships', {source_character_id: row.id})));
    // 别名合并进角色行：卡片和详情都要展示，体检/进展也按别名统计。
    const aliases = await allRows('/character-aliases', {project_id: projectId});
    const aliasesByCharacter = aliases.reduce((map, item) => {
      (map[item.character_id] = map[item.character_id] || []).push(item.alias);
      return map;
    }, {});
    if (current('characters', token)) {
      state.characters = rows.map(row => ({...row, aliases: aliasesByCharacter[row.id] || []}));
      state.characterProfiles = profiles;
      state.characterProgress = progress;
      state.factions = factions;
      state.characterRelationships = relationshipsByCharacter.flat();
    }
  } catch (error) {
    if (current('characters', token)) state.characterError = error.message;
  } finally {
    if (current('characters', token)) { state.characterLoading = false; render(); }
  }
}

async function moreCharacterProgress() {
  const projectId = state.project.id;
  const previous = state.characterProgress;
  if (!previous?.has_more || state.characterLoading) return;
  const request = key('characters');
  state.characterLoading = true;
  render();
  try {
    const page = await api(`/writing/projects/${projectId}/character-progress`, {filters: {offset: previous.items.length}});
    if (current('characters', request)) state.characterProgress = {...page, items: [...previous.items, ...page.items]};
  } catch (error) { if (current('characters', request)) notify(`正文进展读取失败：${error.message}`, 'error'); }
  finally { if (current('characters', request)) { state.characterLoading = false; render(); } }
}

function characterProgressView(id) {
  const entries = (state.characterProgress?.items || []).filter(row => row.character_id === id);
  return stack(rule(), element('h3', {}, '正文进展（已发生）'),
    ...entries.map(row => element('details', {class: 'character-fact'},
      element('summary', {}, `第 ${row.chapter_number} 章 · ${row.title || '未命名章节'}`),
      details(['本章行动与结果', row.actions], ['截至本章状态', row.current_state], ['人物关系', row.relationships]),
      element('details', {}, element('summary', {}, '正文依据'),
        ...row.evidence.map(quote => element('blockquote', {class: 'consistency-quote'}, quote))))),
    entries.length ? null : muted('尚无已分析的正文进展；打开章节后点击「分析人物进展」即可单独生成。'));
}

function characterTreeNode(character, edge, byId, ancestors, visited) {
  if (visited.has(character.id)) return null;
  visited.add(character.id);
  const nextAncestors = new Set(ancestors).add(character.id);
  const related = (state.characterRelationships || []).flatMap(relation => {
    const sourceId = Number(relation.source_character_id);
    const targetId = Number(relation.target_character_id);
    const otherId = sourceId === character.id ? targetId : targetId === character.id ? sourceId : null;
    if (otherId == null || nextAncestors.has(otherId)) return [];
    const other = byId.get(otherId);
    if (!other) return [];
    const direction = sourceId === character.id ? '' : '对其：';
    return [{character: other, edge: {id: relation.id,
      label: `${direction}${relation.relationship_type}${relation.description ? ` · ${relation.description}` : ''}`}}];
  });
  return element('li', {class: 'character-tree-node'},
    element('div', {class: 'tree-person'}, edge ? element('span', {class: 'tree-edge'}, edge.label || edge) : null,
      edge?.id ? button('删除关系', () => deleteCharacterRelationship(edge.id), 'secondary tree-action', readOnlyProject()) : null,
      element('strong', {}, character.name), pill(character.role),
      character.faction_id ? muted((state.factions || []).find(faction => faction.id === character.faction_id)?.name || '所属势力') : null,
      character.summary ? muted(character.summary) : null),
    related.length ? element('ul', {}, ...related.map(item => characterTreeNode(
      item.character, item.edge, byId, nextAncestors, visited))) : null);
}

async function deleteCharacterRelationship(id) {
  if (!window.confirm('确定删除这条角色关系吗？')) return;
  try {
    await api(`/character-relationships/${id}`, {method: 'DELETE'});
    notify('角色关系已删除。');
    await loadCharacters();
  } catch (error) { notify(`删除角色关系失败：${error.message}`, 'error'); }
}

function characterTreeView() {
  const characters = state.characters || [];
  const leads = characters.filter(row => row.role.startsWith('主角'));
  const byId = new Map(characters.map(row => [row.id, row]));
  const connected = new Set();
  const roots = leads.map(lead => {
    const visited = new Set();
    const node = characterTreeNode(lead, '', byId, new Set(), visited);
    visited.forEach(id => connected.add(id));
    return node;
  });
  const unlinked = characters.filter(row => !connected.has(row.id));
  return panel('角色关系树', stack(
    muted('以男女主为根，根据已记录的人物关系展开；关系方向会显示在连接标签中。尚未关联到主角的人物单独列出。'),
    leads.length ? element('ul', {class: 'character-tree'}, ...roots) : muted('还没有男女主。'),
    unlinked.length ? stack(element('h3', {}, leads.length ? '尚未连入主角关系网' : '全部角色'),
      element('ul', {class: 'character-tree'}, ...unlinked.map(row => characterTreeNode(
        row, '未设置关系', byId, new Set(), new Set())))) : null));
}

function factionTreeView() {
  const factions = state.factions || [];
  const characters = state.characters || [];
  const factionNodes = factions.map(faction => {
    const members = characters.filter(row => Number(row.faction_id) === Number(faction.id));
    return element('li', {class: 'faction-tree-node'},
      element('div', {class: 'tree-faction'}, element('strong', {}, faction.name),
        faction.faction_type ? pill(faction.faction_type) : null,
        faction.alignment ? pill(faction.alignment) : null,
        faction.behavior ? pill(faction.behavior) : null,
        faction.leader ? muted(`领袖：${faction.leader}`) : null,
        faction.summary ? muted(faction.summary) : null,
        faction.relationships ? details(['势力关系', faction.relationships]) : null),
      members.length ? element('ul', {}, ...members.map(row => element('li', {class: 'tree-person'},
        element('strong', {}, row.name), pill(row.role), row.summary ? muted(row.summary) : null))) :
        element('ul', {}, element('li', {class: 'tree-empty'}, muted('暂无角色归属'))));
  });
  const unassigned = characters.filter(row => !factions.some(faction => Number(faction.id) === Number(row.faction_id)));
  if (unassigned.length) factionNodes.push(element('li', {class: 'faction-tree-node'},
    element('div', {class: 'tree-faction'}, element('strong', {}, '未加入势力')),
    element('ul', {}, ...unassigned.map(row => element('li', {class: 'tree-person'},
      element('strong', {}, row.name), pill(row.role), row.summary ? muted(row.summary) : null)))));
  return panel('势力树', stack(
    muted('按所属势力归组人物；可在角色档案卡中调整归属。'),
    factionNodes.length ? element('ul', {class: 'faction-tree'}, ...factionNodes) :
      muted('当前世界观还没有势力档案，可点击上方「新建势力」。')));
}

function characterRelationshipDialog(sourceId = null) {
  const characters = state.characters || [];
  if (characters.length < 2) { notify('至少需要两位角色才能建立关系。'); return; }
  const sourceChoices = characters.map(row => ({value: row.id, label: `${row.name} · ${row.role}`}));
  const targetChoices = characters.filter(row => row.id !== sourceId).map(row => ({value: row.id, label: `${row.name} · ${row.role}`}));
  openAction({title: '整理角色关系', description: '记录一条有方向的人物关系；保存后会在男女主关系树中展开。',
    submit: '保存关系', fields: [
      {name: 'source_character_id', label: '关系发起角色', type: 'select', value: sourceId || sourceChoices[0].value, choices: sourceChoices},
      {name: 'target_character_id', label: '关联角色', type: 'select', value: targetChoices[0].value, choices: targetChoices},
      {name: 'relationship_type', label: '关系类型', type: 'text', required: true, maxlength: 100, placeholder: '例如：师徒、同盟、亲属'},
      {name: 'description', label: '关系说明', type: 'textarea', required: true, maxlength: 2000, rows: 3},
    ],
    send: data => post('/character-relationships', {...data,
      source_character_id: Number(data.source_character_id), target_character_id: Number(data.target_character_id)}),
    success: () => '角色关系已保存。', after: loadCharacters});
}

function createFactionDialog() {
  const worldId = state.worlds[0]?.id;
  if (!worldId) { notify('请先设置当前世界观。'); return; }
  openAction({title: '新建势力', description: '创建后可在角色档案卡中设置角色所属势力。',
    submit: '保存势力', fields: [
      {name: 'name', label: '势力名称', type: 'text', required: true, maxlength: 160},
      {name: 'faction_type', label: '势力类型', type: 'text', maxlength: 120, placeholder: '例如：宗门、家族、商会'},
      {name: 'alignment', label: '势力立场', type: 'select', value: '', choices: factionChoiceOptions(factionAlignments)},
      {name: 'behavior', label: '行事方式（可选）', type: 'select', value: '', choices: factionChoiceOptions(factionBehaviors)},
      {name: 'summary', label: '势力简介', type: 'textarea', required: true, rows: 3},
      {name: 'goal', label: '势力目标', type: 'textarea', rows: 2},
      {name: 'leader', label: '领袖', type: 'text', maxlength: 160},
      {name: 'territory', label: '领地', type: 'text', maxlength: 300},
      {name: 'strengths', label: '优势', type: 'textarea', rows: 2},
      {name: 'weaknesses', label: '弱点', type: 'textarea', rows: 2},
      {name: 'relationships', label: '与其他势力的关系', type: 'textarea', rows: 2},
    ],
    send: data => post('/factions', {...data, world_id: worldId}),
    success: () => '势力已保存。', after: loadCharacters});
}

function characterFactionDialog(character) {
  const factions = state.factions || [];
  const factionChoices = [{value: '', label: '未加入势力'},
    ...factions.map(row => ({value: row.id, label: `${row.name}${row.faction_type ? ` · ${row.faction_type}` : ''}`}))];
  openAction({title: `设置「${character.name}」的势力`, description: '角色只归属一个主要势力；选择“未加入势力”可解除当前归属。',
    submit: '保存归属', fields: [{name: 'faction_id', label: '所属势力', type: 'select',
      value: character.faction_id ?? '', choices: factionChoices}],
    send: data => api(`/characters/${character.id}`, {method: 'PATCH', data: {
      faction_id: data.faction_id ? Number(data.faction_id) : null,
    }}),
    success: () => '角色势力归属已更新。', after: loadCharacters});
}

function characterDetailDialog(row) {
  const outlineId = state.characterOutlineId || state.outlines[0]?.id;
  const body = stack(
    row.profile_stale ? muted('角色档案改动后尚未重算分卷档案与人物进展，建议重新生成一次阶段档案。') : null,
    details(['简介与剧情作用', row.summary], ['性别与年龄', [row.gender, row.age].filter(Boolean).join(' · ')],
      ['外貌特征', row.appearance], ['说话方式与口头禅', row.speech_style],
      ['别名/称谓', (row.aliases || []).join('、')],
      ['性格', row.personality], ['背景经历', row.background],
      ['目标', row.goal], ['动机', row.motivation], ['弱点', row.weakness],
      ['成长弧线', row.arc_stage ? `${row.arc_stage} · ${row.character_arc}` : row.character_arc],
      ['能力', row.abilities], ['首次出场章节', row.first_appearance_chapter ? String(row.first_appearance_chapter) : null]),
    characterProgressView(row.id),
    ...(state.characterProfiles?.items || []).filter(profile => profile.character_id === row.id).map(profile =>
      stack(rule(), element('h3', {}, `第 ${profile.volume_number} 卷 · ${profile.volume_title}`),
        prose(profile.scenes), muted(profileProgress(profile.progress)))),
    actions(mutationButton('按要求重新生成档案', () => closeActionThen(() => characterRegenerateDialog(row)), 'secondary',
        state.busy || state.worlds.length !== 1),
      mutationButton('新增关系', () => closeActionThen(() => characterRelationshipDialog(row.id)), 'secondary', state.busy || state.characters.length < 2),
      mutationButton('设置势力', () => closeActionThen(() => characterFactionDialog(row)), 'secondary', state.busy || state.worlds.length !== 1),
      mutationButton('生成阶段档案', () => closeActionThen(() => characterProfileDialog(null, row.id)), 'secondary',
        state.busy || !outlineId || state.worlds.length !== 1)));
  overviewParameterDialog(`角色 · ${row.name}`, body);
}

let characterTemplateResults = [];
let characterTemplateSaved = [];
let characterTemplateQuery = '';
let characterTemplateWork = '';
let characterTemplateSource = '';
let characterTemplateGenre = '';
let characterTemplateAnalyzing = false;
let characterTemplateAnalyzed = false;
let characterTemplateCreating = false;
let characterTemplateSharedFilter = new Set();
let characterTemplatePositionFilter = new Set();
let characterTemplateFunctionFilter = new Set();
let characterTemplateGenreFilter = new Set();
let characterTemplateSourceFilter = new Set();
let characterTemplatePage = 1;
let characterTemplateExpanded = '';
let characterTemplateSelectedId = null;
let characterTemplateDetailId = null;
let characterTemplateSearch = '';
let characterTemplateChat = [];
let characterTemplateChatDraft = null;
let characterTemplateChatBusy = false;
let characterTemplateEditingId = null;
let characterTemplateLatestReply = '';
let characterTemplateLoadError = '';
const characterTemplatePageSize = 6;

function characterTemplateRolePosition(item) {
  const position = String(item?.role_position || '').trim();
  if (characterRolePositions.includes(position)) return position;
  const legacy = {'主角': '主角', '女主': '核心角色', '反派': '核心角色', '配角': '配角', '其他': '背景群像'};
  return legacy[String(item?.category || '').trim()] || '配角';
}

function characterTemplateRoleFunctions(item) {
  if (Array.isArray(item?.role_functions)) {
    return item.role_functions.filter(value => characterRoleFunctions.includes(value));
  }
  const legacy = {'女主': ['女主'], '反派': ['反派·对手'], '其他': ['其他']};
  return legacy[String(item?.category || '').trim()] || [];
}

function characterTemplateLeadCandidate(item) {
  if (typeof item?.lead_candidate === 'boolean') return item.lead_candidate;
  if (item?.role_position) return item.role_position === '主角';
  return String(item?.category || '').trim() === '主角';
}

function characterTemplateTone(item) {
  return {'主角': 'sage', '核心角色': 'sky', '配角': 'sand', '背景群像': 'plain'}[characterTemplateRolePosition(item)] || 'plain';
}

function characterTemplateAnalysis(item) {
  const analysis = String(item.analysis || '').trim();
  if (!analysis) return null;
  return element('details', {class: 'template-analysis', click: event => event.stopPropagation()},
    element('summary', {}, '分析思路'), prose(analysis));
}

function characterTemplateCard(item, index, selectable = false) {
  const key = selectable ? `result-${index}` : `saved-${item.id}`;
  const expanded = characterTemplateExpanded === key;
  const position = characterTemplateRolePosition(item);
  const functions = characterTemplateRoleFunctions(item);
  const own = String(item.account_id) === String(account?.id);
  const checkbox = selectable ? element('input', {type: 'checkbox', checked: true,
    'data-template-index': String(index), click: event => event.stopPropagation()}) : null;
  const share = !selectable && own ? element('label', {class: 'template-share', click: event => event.stopPropagation()},
    element('input', {type: 'checkbox', checked: Boolean(item.is_shared),
      click: event => event.stopPropagation(),
      change: () => void toggleCharacterTemplateShared(item)}),
    '共享给全账号') : null;
  const remove = !selectable && own ? element('button', {type: 'button', class: 'button danger',
    click: event => { event.stopPropagation(); void deleteCharacterTemplate(item.id); }}, '删除') : null;
  return element('article', {class: 'character-template-card',
    'aria-expanded': String(expanded),
    click: () => { characterTemplateExpanded = expanded ? '' : key; render(); }},
  element('header', {class: 'character-template-head'},
    element('div', {class: 'character-template-title'},
      checkbox,
      element('strong', {}, item.name),
      item.source ? element('span', {class: 'template-source'}, item.source) : null),
    element('div', {class: 'hero-meta'},
      pill(position),
      characterTemplateLeadCandidate(item) ? pill('可作主角') : null,
      item.is_shared ? pill('全账号共享') : null,
      !selectable && !own ? pill('他人共享') : null)),
  element('p', {class: 'template-intro'}, item.summary || '暂无简介'),
  expanded ? stack(
    functions.length ? element('div', {class: 'template-meta'}, ...functions.map(fn => pill(fn))) : null,
    item.traits?.length ? element('div', {class: 'template-meta'}, ...item.traits.map(trait => pill(trait))) : null,
    item.motivation ? muted(`核心动机：${item.motivation}`) : null,
    item.conflict ? muted(`主要冲突：${item.conflict}`) : null,
    item.arc ? muted(`成长弧线：${item.arc}`) : null,
    item.appeal ? muted(`记忆点：${item.appeal}`) : null,
    item.charm ? muted(`角色魅力：${item.charm}`) : null,
    characterTemplateAnalysis(item),
    item.source_url ? muted(`来源：${item.source_url}`) : null,
    !selectable ? element('footer', {class: 'character-template-foot'},
      own ? element('button', {type: 'button', class: 'button secondary',
        click: event => { event.stopPropagation(); startCharacterTemplateChat(item); }}, '扩展角色') : null,
      share || muted('来自其他账号的共享模板'), remove) : null) : muted('点击卡片查看完整人物构造'),
  );
}

function characterTemplateResultsPanel() {
  if (!characterTemplateResults.length) {
    return characterTemplateAnalyzed ? panel('分析结果', muted('没有识别到角色。请补充作品名，或换一个角色再试。')) : null;
  }
  return panel(`分析结果（${characterTemplateResults.length}）`, stack(
    muted('勾选要保存的角色版本；点击卡片可查看完整人物构造与分析思路。'),
    element('div', {class: 'character-template-cards'}, ...characterTemplateResults.map((item, index) =>
      characterTemplateCard(item, index, true))),
    actions(button('保存选中模板', () => void saveSelectedCharacterTemplates(), 'primary'))));
}

function characterTemplateMultiFilter(label, options, selected, onChange = null) {
  const count = selected.size;
  const changed = onChange || (() => {
    characterTemplatePage = 1;
    characterTemplateSelectedId = null;
    render();
  });
  const details = element('details', {class: 'character-multi-filter'},
    element('summary', {}, `${label}${count ? ` · ${count}` : ' · 全部'}`),
    element('div', {class: 'character-multi-filter-menu'},
      ...options.map(([value, text]) => {
        const box = element('input', {type: 'checkbox', checked: selected.has(value)});
        box.addEventListener('change', () => {
          if (box.checked) selected.add(value);
          else selected.delete(value);
          changed();
        });
        return element('label', {class: 'character-multi-filter-option'}, box, element('span', {}, text));
      }),
      button('清空', () => { selected.clear(); changed(); }, 'secondary')));
  return details;
}

function characterTemplateFilters() {
  const positions = [...new Set(characterTemplateSaved.map(characterTemplateRolePosition))];
  const functions = [...new Set(characterTemplateSaved.flatMap(characterTemplateRoleFunctions))];
  const genres = [...new Set(characterTemplateSaved.map(item => item.genre || '未分类'))];
  const sources = [...new Set(characterTemplateSaved.map(item => item.source || '未注明'))];
  return element('div', {class: 'template-filters'},
    characterTemplateMultiFilter('共享', [['shared', '共享'], ['private', '非共享']], characterTemplateSharedFilter),
    characterTemplateMultiFilter('角色定位', positions.map(value => [value, value]), characterTemplatePositionFilter),
    characterTemplateMultiFilter('功能标签', functions.map(value => [value, value]), characterTemplateFunctionFilter),
    characterTemplateMultiFilter('作品类型', genres.map(value => [value, value]), characterTemplateGenreFilter),
    characterTemplateMultiFilter('作品', sources.map(value => [value, value]), characterTemplateSourceFilter));
}

function templateMatchKey(value) {
  return String(value || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
}

async function openCharacterTemplateByName(name, source) {
  const wanted = templateMatchKey(name);
  const wantedSource = templateMatchKey(source);
  const matchOf = item => templateMatchKey(item.name) === wanted &&
    templateMatchKey(item.source) === wantedSource;
  if (!characterTemplateSaved.some(matchOf)) await loadCharacterTemplates();
  const match = characterTemplateSaved.find(matchOf);
  if (!match) {
    notify(`角色模板库里还没有「${name}」，可先在角色模板库分析该角色。`, 'error');
    return;
  }
  characterTemplateSharedFilter.clear();
  characterTemplatePositionFilter.clear();
  characterTemplateFunctionFilter.clear();
  characterTemplateGenreFilter.clear();
  characterTemplateSourceFilter.clear();
  characterTemplateSearch = '';
  characterTemplateCreating = false;
  characterTemplateEditingId = null;
  characterTemplateDetailId = match.id;
  characterTemplatePage = 1;
  state.screen = 'templates';
  render();
}

async function openFactionTemplateByName(name, source) {
  const wanted = templateMatchKey(name);
  const wantedSource = templateMatchKey(source);
  const matchOf = item => templateMatchKey(item.name) === wanted &&
    templateMatchKey(item.source) === wantedSource;
  if (!factionTemplateSaved.some(matchOf)) await loadFactionTemplates();
  const match = factionTemplateSaved.find(matchOf);
  if (!match) {
    notify(`势力模板库里还没有「${name}」，角色分析时会自动创建缺失势力模板。`, 'error');
    return;
  }
  factionTemplateSourceFilter.clear();
  factionTemplateSearch = '';
  factionTemplateCreating = false;
  factionTemplateDetailId = match.id;
  factionTemplatePage = 1;
  state.screen = 'faction-templates';
  render();
}

function characterTemplateListCard(item, selected) {
  const position = characterTemplateRolePosition(item);
  return element('button', {type: 'button', class: 'template-library-item',
    'aria-current': selected ? 'true' : 'false',
    click: () => { characterTemplateSelectedId = item.id; render(); }},
  element('div', {class: 'template-library-item-head'},
    element('strong', {}, item.name),
    item.source ? element('span', {}, item.source) : null),
  element('p', {}, item.summary || '暂无简介'),
  element('div', {class: 'template-library-item-meta'},
    pill(position), characterTemplateLeadCandidate(item) ? pill('可作主角') : null,
    item.is_shared ? pill('共享') : null));
}

function characterTemplateDetail(item) {
  if (!item) return muted('左侧没有可展示的模板。');
  const own = String(item.account_id) === String(account?.id);
  const position = characterTemplateRolePosition(item);
  const functions = characterTemplateRoleFunctions(item);
  return element('div', {class: 'template-detail-wrap'},
    element('div', {class: 'template-detail-head'},
      element('div', {class: 'hero-meta'},
        pill(position),
        characterTemplateLeadCandidate(item) ? pill('可作主角') : null,
        item.is_shared ? pill('全账号共享') : null,
        !own ? pill('他人共享') : null,
        item.source ? pill(item.source) : null),
      element('h3', {class: 'template-summary-name'}, item.name),
      item.source ? muted(`模板来源：${item.source}`) : null),
    element('div', {class: 'template-detail-scroll'}, stack(
      item.summary ? prose(item.summary) : null,
      functions.length ? muted(`功能标签：${functions.join('、')}`) : null,
      item.traits?.length ? element('div', {class: 'template-meta'}, ...item.traits.map(trait => pill(trait))) : null,
      item.motivation ? muted(`核心动机：${item.motivation}`) : null,
      item.conflict ? muted(`主要冲突：${item.conflict}`) : null,
      item.arc ? muted(`成长弧线：${item.arc}`) : null,
      item.appeal ? muted(`记忆点：${item.appeal}`) : null,
      item.charm ? muted(`角色魅力：${item.charm}`) : null,
      characterTemplateAnalysis(item),
      item.source_url ? muted(`来源链接：${item.source_url}`) : null)),
    element('footer', {class: 'character-template-foot template-detail-foot'},
      own ? element('button', {type: 'button', class: 'button secondary',
        click: () => startCharacterTemplateChat(item)}, '扩展角色') : null,
      own ? element('label', {class: 'template-share'},
        element('input', {type: 'checkbox', checked: Boolean(item.is_shared),
          change: () => void toggleCharacterTemplateShared(item)}), '共享给全账号') : muted('来自其他账号的共享模板'),
      own ? button('删除', () => deleteCharacterTemplate(item.id), 'danger') : null));
}

function characterKitCard(item) {
  const position = characterTemplateRolePosition(item);
  const functions = characterTemplateRoleFunctions(item);
  const factions = Array.isArray(item.factions) ? item.factions : [];
  const tone = characterTemplateTone(item);
  const marks = [characterTemplateLeadCandidate(item) ? '可作主角' : '', item.is_shared ? '共享' : '']
    .filter(Boolean).join(' · ');
  return element('button', {type: 'button', class: `character-kit-card tone-${tone}`,
    click: () => { characterTemplateDetailId = item.id; render(); }},
  element('div', {class: 'character-kit-card-top'},
    element('span', {class: 'character-kit-category'},
      item.source ? `${item.source.startsWith('《') ? item.source : `《${item.source}》`}:${position}` : position),
    marks ? element('span', {class: 'character-kit-shared'}, marks) : null),
  element('h3', {}, item.name),
  element('div', {class: 'character-kit-tags'},
    ...functions.map(name => element('span', {}, name)),
    ...(factions.length ? factions.map(name => element('span', {class: 'faction-chip'}, name))
      : [element('span', {class: 'faction-chip'}, '散人')]),
    ...(item.traits || []).map(trait => element('span', {}, trait))),
  element('p', {class: 'character-kit-summary'}, item.summary || '暂无简介'));
}

function templateDetailSection(title, value, wide = false) {
  if (value == null || value === '') return null;
  return element('section', {class: wide ? 'wide' : null}, element('h3', {}, title),
    typeof value === 'string' ? prose(value) : value);
}

function templateDetailMeta(title, rows) {
  const filled = rows.filter(([, value]) => value != null && String(value).trim() !== '');
  if (!filled.length) return null;
  return element('section', {}, element('h3', {}, title),
    element('div', {class: 'template-detail-meta'}, ...filled.map(([label, value]) =>
      element('div', {class: 'template-detail-meta-row'},
        element('span', {}, label), element('strong', {}, String(value))))));
}

function templateDetailShell({tone = 'plain', category, name, source, tags = [], monogram = '',
                              onBack, buttons = [], main = [], aside = []}) {
  const heroTags = tags.filter(Boolean);
  const mainSections = main.filter(Boolean);
  return element('div', {class: 'character-kit-detail'},
    element('div', {class: 'character-kit-detail-bar'},
      button('← 返回模板库', onBack, 'secondary'),
      actions(...buttons.filter(Boolean))),
    element('div', {class: 'character-kit-detail-scroll'},
      element('header', {class: `character-kit-hero tone-${tone}`},
        element('div', {class: 'character-kit-monogram'}, (name || monogram || '模').slice(0, 1)),
        element('div', {class: 'character-kit-hero-copy'},
          category ? element('span', {class: 'character-kit-category'}, category) : null,
          element('h2', {}, name || '未命名模板'),
          source ? element('p', {}, source) : null,
          heroTags.length ? element('div', {class: 'character-kit-tags'}, ...heroTags) : null)),
      element('div', {class: 'character-kit-detail-grid'},
        element('div', {class: 'character-kit-main'},
          ...(mainSections.length ? mainSections : [muted('暂无详细信息')])),
        element('aside', {class: 'character-kit-aside'}, ...aside.filter(Boolean)))));
}

function characterKitDetail(item) {
  if (!item) return muted('模板不存在。');
  const own = String(item.account_id) === String(account?.id);
  const factions = Array.isArray(item.factions) ? item.factions : [];
  const tags = (Array.isArray(item.tags) ? item.tags : []).filter(tag => tag && tag !== '散人');
  const position = characterTemplateRolePosition(item);
  const functions = characterTemplateRoleFunctions(item);
  const lead = characterTemplateLeadCandidate(item);
  const tone = characterTemplateTone(item);
  const factionContent = factions.length
    ? element('div', {class: 'template-meta'}, ...factions.map(name =>
      element('button', {type: 'button', class: 'faction-link', title: '查看势力模板',
        click: () => void openFactionTemplateByName(name, item.source)}, name)))
    : element('div', {class: 'template-meta'}, element('span', {class: 'faction-chip'}, '散人'));
  const main = [
    templateDetailSection('人物小传', item.summary || '暂无简介', true),
    templateDetailSection('核心动机', item.motivation),
    templateDetailSection('主要冲突', item.conflict),
    templateDetailSection('成长弧线', item.arc),
    templateDetailSection('记忆点', item.appeal),
    templateDetailSection('角色魅力', item.charm, true),
    templateDetailSection('技能档案', item.skills, true),
    templateDetailSection('分析思路', item.analysis, true),
  ];
  const aside = [
    templateDetailSection('势力', factionContent),
    templateDetailMeta('模板信息', [
      ['模板来源', item.source || '未注明'],
      ['作品类型', item.genre || '未分类'],
      ['角色定位', position],
      ['功能标签', functions.length ? functions.join('、') : '未标注'],
      ['可作主角', lead ? '是' : '否'],
      ['功能定位', item.archetype || '未填写'],
    ]),
    tags.length ? templateDetailSection('标签', element('div', {class: 'template-meta'},
      ...tags.map(tag => element('span', {class: 'faction-chip'}, tag)))) : null,
    item.source_url ? templateDetailSection('来源链接', item.source_url) : null,
    element('section', {}, element('h3', {}, '共享'),
      own ? element('label', {class: 'template-share'},
        element('input', {type: 'checkbox', checked: Boolean(item.is_shared),
          change: () => void toggleCharacterTemplateShared(item)}), '共享给全账号')
        : muted('来自其他账号的共享模板')),
  ];
  return templateDetailShell({
    tone, category: position, name: item.name, source: item.source,
    tags: [...functions.map(name => element('span', {}, name)),
      ...(item.traits || []).map(trait => element('span', {}, trait))],
    onBack: () => { characterTemplateDetailId = null; render(); },
    buttons: [own ? button('编辑分类', () => editCharacterTemplateClassification(item), 'secondary') : null,
      own ? button('扩展角色', () => startCharacterTemplateChat(item), 'secondary') : null,
      own ? button('删除', () => deleteCharacterTemplate(item.id), 'danger') : null],
    main, aside,
  });
}

function editCharacterTemplateClassification(item) {
  const currentPosition = characterTemplateRolePosition(item);
  const currentFunctions = characterTemplateRoleFunctions(item);
  const fields = [
    {name: 'role_position', label: '叙事位置', type: 'select', value: currentPosition,
      choices: characterRolePositions.map(value => ({value, label: value}))},
  ];
  const extra = element('div', {class: 'character-role-edit-extra'},
    element('div', {class: 'control'},
      element('span', {}, '功能标签（可多选）'),
      element('div', {class: 'character-role-function-grid'},
        ...characterRoleFunctions.map((value, index) => element('label', {class: 'control-checkbox'},
          element('input', {type: 'checkbox', name: `function_${index}`,
            checked: currentFunctions.includes(value)}), value)))),
    element('label', {class: 'control control-checkbox'},
      element('input', {type: 'checkbox', name: 'lead_candidate',
        checked: characterTemplateLeadCandidate(item)}),
      '可作主角（新小说阶段 3：系统会自动生成并确定唯一主角）'));
  openAction({
    title: `编辑分类 · ${item.name}`,
    description: '叙事位置表示角色在故事中的层级；功能标签可多选；可作主角仅作为角色模板参考，系统会自动生成并确定唯一主角。',
    submit: '保存分类',
    fields,
    extra,
    send: async data => {
      const roleFunctions = characterRoleFunctions.filter((_, index) =>
        data[`function_${index}`] === true || data[`function_${index}`] === 'on');
      const result = await api(`/character-templates/${item.id}`, {method: 'PATCH', data: {
        role_position: data.role_position,
        role_functions: roleFunctions,
        lead_candidate: Boolean(data.lead_candidate),
      }});
      return result.item || result;
    },
    success: () => '角色分类已保存。',
    after: async () => { await loadCharacterTemplates(); },
  });
}

function markCharacterTagOverflow() {
  document.querySelectorAll('.character-kit-tags').forEach(tags => {
    const spans = [...tags.querySelectorAll('span:not(.character-kit-more)')];
    const existing = tags.querySelector('.character-kit-more');
    if (existing) existing.remove();
    spans.forEach(span => { span.style.display = ''; });
    if (tags.scrollWidth <= tags.clientWidth + 1) return;
    const more = document.createElement('span');
    more.className = 'character-kit-more';
    more.textContent = '…';
    tags.append(more);
    for (let index = spans.length - 1; index >= 0; index -= 1) {
      spans[index].style.display = 'none';
      if (tags.scrollWidth <= tags.clientWidth + 1) break;
    }
  });
}

function characterTemplateStats() {
  const sharedCount = characterTemplateSaved.filter(item => item.is_shared).length;
  const positionCount = new Set(characterTemplateSaved.map(characterTemplateRolePosition)).size;
  const genreCount = new Set(characterTemplateSaved.map(item => item.genre || '未分类')).size;
  return element('div', {class: 'character-kit-stats'},
    element('div', {}, element('strong', {}, String(characterTemplateSaved.length).padStart(2, '0')), element('span', {}, '全部模板')),
    element('div', {}, element('strong', {}, String(sharedCount).padStart(2, '0')), element('span', {}, '全账号共享')),
    element('div', {}, element('strong', {}, String(positionCount).padStart(2, '0')), element('span', {}, '角色定位')),
    element('div', {}, element('strong', {}, String(genreCount).padStart(2, '0')), element('span', {}, '作品类型')));
}

function characterTemplateSavedPanel() {
  if (characterTemplateLoadError) {
    return element('section', {class: 'panel character-kit'},
      empty('角色模板读取失败', characterTemplateLoadError,
        button('重试读取', () => void loadCharacterTemplates(), 'primary')));
  }
  const filtered = characterTemplateSaved.filter(item => {
    if (characterTemplateSharedFilter.size) {
      const sharing = item.is_shared ? 'shared' : 'private';
      if (!characterTemplateSharedFilter.has(sharing)) return false;
    }
    if (characterTemplatePositionFilter.size &&
        !characterTemplatePositionFilter.has(characterTemplateRolePosition(item))) return false;
    if (characterTemplateFunctionFilter.size &&
        !characterTemplateRoleFunctions(item).some(value => characterTemplateFunctionFilter.has(value))) return false;
    if (characterTemplateGenreFilter.size &&
        !characterTemplateGenreFilter.has(item.genre || '未分类')) return false;
    if (characterTemplateSourceFilter.size &&
        !characterTemplateSourceFilter.has(item.source || '未注明')) return false;
    const search = characterTemplateSearch.trim().toLowerCase();
    return !search || [item.name, item.source, item.genre, item.summary,
      characterTemplateRolePosition(item), ...characterTemplateRoleFunctions(item), ...(item.traits || [])]
      .some(value => String(value || '').toLowerCase().includes(search));
  });
  const detail = filtered.find(item => item.id === characterTemplateDetailId);
  if (characterTemplateDetailId && detail) return characterKitDetail(detail);
  characterTemplateDetailId = null;
  const pages = Math.max(1, Math.ceil(filtered.length / characterTemplatePageSize));
  characterTemplatePage = Math.min(Math.max(1, characterTemplatePage), pages);
  const rows = filtered.slice((characterTemplatePage - 1) * characterTemplatePageSize,
    characterTemplatePage * characterTemplatePageSize);
  const search = element('input', {class: 'character-kit-search', maxlength: 100,
    value: characterTemplateSearch, placeholder: '搜索角色、来源或性格标签'});
  search.addEventListener('change', () => { characterTemplateSearch = search.value; characterTemplatePage = 1; render(); });
  const genreCount = new Set(characterTemplateSaved.map(item => item.genre || '未分类')).size;
  const head = element('div', {class: 'character-kit-head'},
    element('div', {class: 'character-kit-head-top'},
      element('div', {}, element('h2', {}, '角色模板库'), muted(`已保存 ${characterTemplateSaved.length} 张`)),
      actions(button('＋ 新增角色模板', startCharacterTemplateAnalysis, 'primary'),
        button('批量分析', () => openTemplateBatchDialog('character'), 'secondary'),
        button('批量删除', () => openTemplateBatchDeleteDialog('character'), 'secondary',
          !characterTemplateSaved.length))),
    element('div', {class: 'character-kit-search-row'}, search, characterTemplateFilters()));

  requestAnimationFrame(markCharacterTagOverflow);
  return element('section', {class: 'panel character-kit'}, head,
    rows.length ? element('div', {class: 'character-kit-grid'}, ...rows.map(characterKitCard))
      : muted(characterTemplateSaved.length ? '没有符合筛选条件的模板。' : '模板库还是空的。点右上角「新增角色模板」开始分析。'),
    element('div', {class: 'template-pager'},
      button('上一页', () => { characterTemplatePage -= 1; render(); }, 'secondary', characterTemplatePage <= 1),
      muted(`第 ${characterTemplatePage} / ${pages} 页`),
      button('下一页', () => { characterTemplatePage += 1; render(); }, 'secondary', characterTemplatePage >= pages)));
}

function characterTemplateCreatePanel() {
  const character = element('input', {id: 'template-character', maxlength: 80, value: characterTemplateQuery,
    placeholder: '例如：萧炎'});
  character.addEventListener('input', () => { characterTemplateQuery = character.value; });
  const work = element('input', {id: 'template-work', maxlength: 120, value: characterTemplateWork,
    placeholder: '例如：斗破苍穹；留空则按作品区分同名角色'});
  work.addEventListener('input', () => { characterTemplateWork = work.value; });
  const genre = element('input', {id: 'template-genre', maxlength: 40,
    value: characterTemplateGenre || state.project?.genre || '', placeholder: '例如：东方玄幻'});
  genre.addEventListener('input', () => { characterTemplateGenre = genre.value; });
  return element('div', {class: 'template-workshop template-create-page'}, stack(
    element('div', {class: 'template-create-topbar'},
      element('div', {class: 'template-create-heading'},
        element('h2', {}, '新增角色模板'),
        muted('提交角色分析任务，完成后自动保存到角色模板库。')),
      actions(button('返回模板库', () => { characterTemplateCreating = false; render(); }, 'secondary'))),
    panel('分析角色模板', stack(
      muted('分析在任务中心运行，可查看思考过程与结果；不满意可到模板详情点「扩展角色」补充内容，再提交扩展任务。'),
      element('div', {class: 'template-query-grid'},
        element('label', {class: 'control'}, '角色名', character),
        element('label', {class: 'control'}, '作品（可选）', work),
        element('label', {class: 'control'}, '题材（可选）', genre)),
      actions(button(characterTemplateAnalyzing ? '正在提交…' : '分析人物构造',
        () => void analyzeCharacterTemplates(), 'primary', characterTemplateAnalyzing),
        button('批量分析', () => openTemplateBatchDialog('character'), 'secondary'))))));
}

function characterTemplateChatScroll() {
  requestAnimationFrame(() => {
    const box = $('template-chat-messages');
    if (box) box.scrollTop = box.scrollHeight;
  });
}

function characterTemplateLiveSummary() {
  const draft = characterTemplateChatDraft;
  if (!draft) return stack(
    muted('还没有足够信息。左侧继续描述角色，右侧会实时生成人物总结。'),
    element('div', {class: 'template-summary-empty'}, '等待角色信息'));
  return stack(
    element('div', {class: 'hero-meta'},
      pill('总结完成'),
      draft.category ? pill(draft.category) : null,
      draft.source ? pill(draft.source) : null),
    element('h3', {class: 'template-summary-name'}, draft.name || '未命名角色'),
    draft.summary ? prose(draft.summary) : muted('等待补充角色经历与性格。'),
    draft.traits?.length ? element('div', {class: 'template-meta'}, ...draft.traits.map(trait => pill(trait))) : null,
    draft.motivation ? muted(`核心动机：${draft.motivation}`) : null,
    draft.conflict ? muted(`主要冲突：${draft.conflict}`) : null,
    draft.arc ? muted(`成长弧线：${draft.arc}`) : null,
    draft.appeal ? muted(`记忆点：${draft.appeal}`) : null,
    draft.charm ? muted(`角色魅力：${draft.charm}`) : null,
    draft.skills ? muted(`技能档案：${draft.skills}`) : null,
    draft.analysis ? element('details', {class: 'template-analysis', open: true},
      element('summary', {}, '分析思路'), prose(draft.analysis)) : null,
    characterTemplateLatestReply ? element('div', {class: 'template-latest'},
      muted('本轮新增'), prose(characterTemplateLatestReply)) : null,
    actions(button(characterTemplateEditingId ? '提交扩展' : '保存为角色模板', () => void saveCharacterTemplateDraft(), 'primary')));
}

function characterTemplateCreateView() {
  const character = element('input', {id: 'template-chat-character', maxlength: 80,
    value: characterTemplateQuery, placeholder: '角色名，例如：萧炎'});
  character.addEventListener('input', () => { characterTemplateQuery = character.value; });
  const work = element('input', {id: 'template-chat-work', maxlength: 120,
    value: characterTemplateWork, placeholder: '作品，例如：斗破苍穹'});
  work.addEventListener('input', () => { characterTemplateWork = work.value; });
  const source = element('input', {id: 'template-chat-source', maxlength: 200,
    value: characterTemplateSource, placeholder: '模板来源，例如：斗破苍穹 / 人物分析'});
  source.addEventListener('input', () => { characterTemplateSource = source.value; });
  const messages = element('div', {class: 'template-chat-messages', id: 'template-chat-messages'},
    ...characterTemplateChat.map(message => element('div', {class: `template-message ${message.role}`},
      element('span', {class: 'template-message-role'}, message.role === 'user' ? '你' : '分析智能体'),
      prose(message.content))));
  const input = element('textarea', {id: 'template-chat-input', rows: 3, maxlength: 3000,
    placeholder: '继续补充：你想让我重点分析他的哪段经历、性格矛盾或人物关系？'});
  const composer = element('form', {class: 'template-chat-composer'},
    input,
    element('button', {type: 'submit', class: 'button primary', disabled: characterTemplateChatBusy},
      characterTemplateChatBusy ? '正在整理…' : '发送并更新总结'));
  composer.addEventListener('submit', event => {
    event.preventDefault();
    void sendCharacterTemplateChat();
  });
  return element('div', {class: 'template-workshop template-create-page'}, stack(
    element('div', {class: 'template-create-topbar'},
      element('div', {class: 'template-create-heading'},
        element('h2', {}, characterTemplateEditingId ? '扩展角色模板' : '新增角色模板'),
        muted(characterTemplateEditingId
          ? '左侧补充内容可即时整理；点「提交扩展」会在任务中心重新分析并更新当前模板。'
          : '左侧对话，右侧实时整理。')),
      actions(button('返回模板库', () => { characterTemplateCreating = false; characterTemplateEditingId = null; render(); }, 'secondary'),
        button('重新载入', () => {
          const item = characterTemplateSaved.find(row => row.id === characterTemplateEditingId);
          if (item) editCharacterTemplate(item);
          else startCharacterTemplateAnalysis();
        }, 'secondary'))),
    element('div', {class: 'template-split'},
      panel('对话历史', stack(
        element('div', {class: 'template-chat-identity three'},
          element('label', {class: 'control'}, '角色', character),
          element('label', {class: 'control'}, '作品', work),
          element('label', {class: 'control'}, '模板来源', source)),
        messages,
        composer)),
      panel('实时总结', element('div', {class: 'template-summary-scroll'}, characterTemplateLiveSummary())))));
}

function characterTemplateDraftOf(item) {
  const fields = ['name', 'source', 'category', 'archetype', 'summary', 'traits', 'motivation',
    'conflict', 'arc', 'appeal', 'charm', 'tags', 'source_url', 'analysis'];
  return Object.fromEntries(fields.filter(field => item[field] != null).map(field => [field, item[field]]));
}

function editCharacterTemplate(item) {
  characterTemplateEditingId = item.id;
  characterTemplateQuery = item.name || '';
  characterTemplateWork = item.source || '';
  characterTemplateSource = item.source || '';
  characterTemplateChatDraft = characterTemplateDraftOf(item);
  characterTemplateLatestReply = '';
  characterTemplateChat = [{role: 'assistant',
    content: `已载入「${item.name}」的现有模板。你可以继续补充经历、性格矛盾或人物关系，我会在右侧实时扩展并更新它。`}];
  characterTemplateCreating = true;
  render();
  characterTemplateChatScroll();
}

function startCharacterTemplateAnalysis() {
  characterTemplateCreating = true;
  characterTemplateEditingId = null;
  characterTemplateAnalyzing = false;
  render();
}

function startCharacterTemplateChat(editItem = null) {
  if (editItem && editItem.id) { editCharacterTemplate(editItem); return; }
  // 新模板不再用聊天直接创建：走「分析人物构造」任务，完成后自动保存。
  startCharacterTemplateAnalysis();
}

async function sendCharacterTemplateChat() {
  if (characterTemplateChatBusy) return;
  const text = $('template-chat-input')?.value.trim() || '';
  if (!text) { notify('请先输入要补充的信息。', 'error'); return; }
  characterTemplateQuery = $('template-chat-character')?.value.trim() || characterTemplateQuery;
  characterTemplateWork = $('template-chat-work')?.value.trim() || characterTemplateWork;
  if (!characterTemplateQuery) { notify('请先填写角色名。', 'error'); return; }
  characterTemplateChat.push({role: 'user', content: text});
  characterTemplateChatBusy = true;
  render();
  characterTemplateChatScroll();
  try {
    const result = await post('/character-templates/chat', {
      character: characterTemplateQuery,
      work: characterTemplateWork,
      genre: characterTemplateGenre || state.project?.genre || '',
      messages: characterTemplateChat,
      template: characterTemplateChatDraft,
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    characterTemplateChat.push({role: 'assistant', content: result.reply});
    characterTemplateLatestReply = result.reply;
    if (result.template) {
      characterTemplateChatDraft = {...(characterTemplateChatDraft || {}), ...result.template};
    }
    if (characterTemplateSource.trim()) {
      characterTemplateChatDraft = {...(characterTemplateChatDraft || {}),
        source: characterTemplateSource.trim()};
    }
  } catch (error) {
    notify(`角色整理失败：${error.message}`, 'error');
  } finally {
    characterTemplateChatBusy = false;
    render();
    characterTemplateChatScroll();
  }
}

async function saveCharacterTemplateDraft() {
  if (!characterTemplateChatDraft) { notify('还没有可保存的总结。', 'error'); return; }
  if (characterTemplateEditingId) {
    if (!characterTemplateChat.some(message => message.role === 'user')) {
      notify('请先在左侧补充要扩展的内容，再提交扩展。', 'error');
      return;
    }
    const path = `/character-templates/${characterTemplateEditingId}/extend/tasks`;
    const payload = {
      messages: characterTemplateChat.map(({role, content}) => ({role, content})),
      thinking: requestThinking(state.modelChoice),
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    };
    state.lastTask = {path, payload};
    try {
      const job = await post(path, payload);
      characterTemplateCreating = false;
      characterTemplateEditingId = null;
      characterTemplateLatestReply = '';
      characterTemplateSource = '';
      characterTemplateChat = [];
      characterTemplateChatDraft = null;
      characterTemplatePage = 1;
      recordJob(job);
      notify('已提交扩展任务，完成后更新到角色模板库。');
      void openProgress(job.id);
      render();
    } catch (error) {
      notify(`提交扩展失败：${error.message}`, 'error');
    }
    return;
  }
  try {
    const data = await post('/character-templates', {templates: [characterTemplateChatDraft]});
    characterTemplateSaved = data.items || [];
    notify(data.summary || '角色模板已保存。', '', 3000);
    characterTemplateCreating = false;
    characterTemplateEditingId = null;
    characterTemplateLatestReply = '';
    characterTemplateSource = '';
    characterTemplateChat = [];
    characterTemplateChatDraft = null;
    characterTemplatePage = 1;
    render();
  } catch (error) {
    notify(`模板保存失败：${error.message}`, 'error');
  }
}

function characterTemplateView() {
  if (characterTemplateCreating) {
    return characterTemplateEditingId ? characterTemplateCreateView() : characterTemplateCreatePanel();
  }
  return element('div', {class: 'template-workshop'}, stack(
    characterTemplateSavedPanel()));
}

async function loadCharacterTemplates() {
  try {
    const data = await api('/character-templates', {filters: {limit: 200}});
    characterTemplateSaved = data.items || [];
    characterTemplateLoadError = '';
  } catch (error) {
    // 读取失败时保留已有列表并明确提示，不能像"没有模板"一样把页面显示成 0 张。
    characterTemplateLoadError = error.message;
    notify(`角色模板读取失败：${error.message}`, 'error');
  }
  if (state.screen === 'templates') render();
}

function openCharacterTemplateLibrary() {
  if (!account) return;
  state.screen = 'templates';
  characterTemplateCreating = false;
  characterTemplateEditingId = null;
  state.projectError = null;
  render();
  void loadCharacterTemplates();
}

async function analyzeCharacterTemplates() {
  if (characterTemplateAnalyzing) return;
  const character = $('template-character')?.value.trim() || '';
  if (!character) { notify('请先填写角色名。', 'error'); return; }
  characterTemplateQuery = character;
  characterTemplateWork = $('template-work')?.value.trim() || '';
  characterTemplateGenre = $('template-genre')?.value.trim() || '';
  characterTemplateAnalyzing = true;
  render();
  try {
    const path = '/character-templates/analyze/tasks';
    const payload = {
      character: characterTemplateQuery,
      work: characterTemplateWork,
      genre: characterTemplateGenre,
      thinking: requestThinking(state.modelChoice),
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    };
    state.lastTask = {path, payload};
    const job = await post(path, payload);
    characterTemplateCreating = false;
    recordJob(job);
    notify('已提交角色模板分析任务，完成后自动保存到模板库。');
    void openProgress(job.id);
  } catch (error) {
    notify(`人物分析提交失败：${error.message}`, 'error');
  } finally {
    characterTemplateAnalyzing = false;
    render();
  }
}

async function saveSelectedCharacterTemplates() {
  const selected = [];
  document.querySelectorAll('[data-template-index]:checked').forEach(input => {
    const item = characterTemplateResults[Number(input.dataset.templateIndex)];
    if (item) selected.push(item);
  });
  if (!selected.length) {
    notify('请先勾选要保存的模板。', 'error');
    return;
  }
  try {
    const data = await post('/character-templates', {templates: selected});
    characterTemplateSaved = data.items || [];
    characterTemplateResults = [];
    characterTemplateAnalyzed = false;
    characterTemplateCreating = false;
    characterTemplatePage = 1;
    characterTemplateExpanded = '';
    notify(data.summary || `已保存 ${selected.length} 个角色模板。`, '', 3000);
    render();
  } catch (error) {
    notify(`模板保存失败：${error.message}`, 'error');
  }
}

async function toggleCharacterTemplateShared(item) {
  try {
    const data = await api(`/character-templates/${item.id}`, {
      method: 'PATCH', data: {shared: !item.is_shared},
    });
    notify(data.item?.is_shared ? '已共享给全账号。' : '已取消共享。');
    await loadCharacterTemplates();
  } catch (error) {
    notify(`共享设置失败：${error.message}`, 'error');
    await loadCharacterTemplates();
  }
}

async function deleteCharacterTemplate(id) {
  if (!window.confirm('确定删除这个角色模板吗？')) return;
  try {
    await api(`/character-templates/${id}`, {method: 'DELETE'});
    notify('角色模板已删除。', '', 3000);
    await loadCharacterTemplates();
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  }
}

function parseTemplateBatchLines(kind, text) {
  const lines = String(text || '').split(/\r?\n/).map(line => line.trim())
    .filter(line => line && !line.startsWith('#'));
  if (!lines.length) throw new Error('请至少输入一行');
  if (lines.length > 30) throw new Error('一次最多 30 条，请分批提交');
  return lines.map((line, index) => {
    const fields = line.split(/[｜|]/).map(part => part.trim());
    if (kind === 'character') {
      if (fields.length > 3) throw new Error(`第 ${index + 1} 行字段过多，最多 3 列：角色名｜作品名｜题材`);
      const [character, work = '', genre = ''] = fields;
      if (!character) throw new Error(`第 ${index + 1} 行缺少角色名`);
      if (character.length > 80 || work.length > 120 || genre.length > 40) {
        throw new Error(`第 ${index + 1} 行字段过长（角色名≤80、作品≤120、题材≤40）`);
      }
      return {character, work, genre};
    }
    if (kind === 'faction') {
      if (fields.length > 4) throw new Error(`第 ${index + 1} 行字段过多，最多 4 列：势力名｜作品名｜切入目标｜补充说明`);
      const [name, source = '', cutInGoal = '', factionInfo = ''] = fields;
      if (!name) throw new Error(`第 ${index + 1} 行缺少势力名`);
      if (name.length > 160 || source.length > 200 || cutInGoal.length > 200 || factionInfo.length > 2000) {
        throw new Error(`第 ${index + 1} 行字段过长（势力名≤160、作品≤200、切入目标≤200、补充说明≤2000）`);
      }
      return {name, source, cut_in_goal: cutInGoal, faction_info: factionInfo};
    }
    if (kind === 'world') {
      if (fields.length > 4) throw new Error(`第 ${index + 1} 行字段过多，最多 4 列：世界/作品名｜分析方式｜模板来源｜补充说明`);
      const [name, analysisMode = '', source = '', worldInfo = ''] = fields;
      if (!name) throw new Error(`第 ${index + 1} 行缺少世界/作品名`);
      if (name.length > 160 || analysisMode.length > 200 || source.length > 200 || worldInfo.length > 2000) {
        throw new Error(`第 ${index + 1} 行字段过长（世界/作品名≤160、分析方式≤200、模板来源≤200、补充说明≤2000）`);
      }
      return {name, source, analysis_mode: analysisMode || '综合', world_info: worldInfo};
    }
    if (fields.length > 5) {
      throw new Error(`第 ${index + 1} 行字段过多，最多 5 列：作品/剧情名｜关键剧情｜题材｜模板来源｜模板类型`);
    }
    const [novel, plotInfo = '', genre = '', source = '', templateType = '完整剧情'] = fields;
    if (!novel) throw new Error(`第 ${index + 1} 行缺少作品/剧情名`);
    if (novel.length > 160 || plotInfo.length > 6000 || genre.length > 40 || source.length > 200) {
      throw new Error(`第 ${index + 1} 行字段过长`);
    }
    const resolvedType = templateType || '完整剧情';
    if (!PLOT_TEMPLATE_TYPES.includes(resolvedType)) {
      throw new Error(`第 ${index + 1} 行模板类型无效，应为：${PLOT_TEMPLATE_TYPES.join('、')}`);
    }
    return {novel, plot_info: plotInfo, genre, source, template_type: resolvedType};
  });
}

function openTemplateBatchDialog(kind) {
  const character = kind === 'character';
  const faction = kind === 'faction';
  const world = kind === 'world';
  const path = character ? '/character-templates/analyze/batch/tasks'
    : faction ? '/faction-templates/analyze/batch/tasks'
      : world ? '/world-templates/analyze/batch/tasks' : '/plot-templates/analyze/batch/tasks';
  const example = character
    ? '萧炎｜斗破苍穹｜东方玄幻\n林动｜武动乾坤\n唐三｜斗罗大陆｜玄幻'
    : faction
      ? '云岚宗｜斗破苍穹｜权力结构｜加玛帝国宗门势力\n萧家｜斗破苍穹\n荒古世家｜遮天｜家族势力'
      : world
        ? '斗破苍穹｜规则体系｜斗破苍穹 / 世界观分析｜斗气是衡量地位的根本力量\n遮天｜力量代价｜遮天｜生命禁区与古经的代价\n凡人修仙传｜综合'
        : '斗破苍穹｜退婚、药老、三年之约｜玄幻｜斗破苍穹 / 剧情分析｜完整剧情\n斗破苍穹｜退婚开局与三年之约｜玄幻｜斗破苍穹 / 剧情分析｜开头模板\n凡人修仙传｜乱星海过渡｜仙侠｜凡人修仙传 / 剧情分析｜过渡模板';
  openAction({
    title: character ? '批量分析角色模板' : faction ? '批量分析势力模板' : world ? '批量分析世界观模板' : '批量分析剧情模板',
    description: character
      ? '每行一条，字段用｜分隔：角色名｜作品名｜题材（后两列可留空）。提交后每条拆成独立子任务，完成后自动保存到角色模板库。'
      : faction
        ? '每行一条，字段用｜分隔：势力名｜作品名｜切入目标｜补充说明（后三列可留空）。提交后每条拆成独立子任务，完成后自动保存到势力模板库。'
        : world
          ? '每行一条，字段用｜分隔：世界/作品名｜分析方式｜模板来源｜补充说明（后三列可留空）。提交后每条拆成独立子任务，完成后自动保存到世界观模板库。'
          : '每行一条，字段用｜分隔：作品/剧情名｜关键剧情｜题材｜模板来源｜模板类型（后三列可留空，类型默认完整剧情）。模板类型可选：完整剧情、开头模板、过渡模板、副本探索模板。提交后每条拆成独立子任务，完成后自动保存对应类型到剧情模板库。',
    submit: '提交批量分析',
    fields: [{name: 'batch_text', label: '批量列表（每行一条）', type: 'textarea', rows: 10, required: true,
      placeholder: `例如：\n${example}`}],
    send: async data => {
      const items = parseTemplateBatchLines(kind, data.batch_text);
      const payload = {items, thinking: requestThinking(state.modelChoice),
        ...(state.modelChoice ? {model: state.modelChoice} : {})};
      state.lastTask = {path, payload};
      const job = await post(path, payload);
      recordJob(job);
      return job;
    },
    success: receipt => `已提交 ${receipt?.title || '批量分析任务'}，正在打开任务进度。`,
    after: receipt => { if (receipt?.id) void openProgress(receipt.id); },
  });
}

const TEMPLATE_BATCH_DELETE = {
  character: {label: '角色模板', endpoint: '/character-templates',
    items: () => characterTemplateSaved, load: loadCharacterTemplates},
  plot: {label: '剧情模板', endpoint: '/plot-templates',
    items: () => plotTemplateSaved, load: loadPlotTemplates},
  world: {label: '世界观模板', endpoint: '/world-templates',
    items: () => worldTemplateSaved, load: loadWorldTemplates},
  faction: {label: '势力模板', endpoint: '/faction-templates',
    items: () => factionTemplateSaved, load: loadFactionTemplates},
};

function openTemplateBatchDeleteDialog(kind) {
  const config = TEMPLATE_BATCH_DELETE[kind];
  if (!config) return;
  const ownTemplates = (config.items() || []).filter(item => {
    const owner = item.account_id;
    return owner == null || !account || String(owner) === String(account.id);
  });
  if (!ownTemplates.length) {
    notify(`没有可删除的${config.label}。`, 'error');
    return;
  }
  const selected = new Set();
  let query = '';
  const list = element('div', {class: 'template-batch-delete-list'});
  const count = element('span', {class: 'muted'}, '已选 0 个');
  const search = element('input', {type: 'search', placeholder: `搜索${config.label}名称、来源或类型`});
  const selectAll = element('input', {type: 'checkbox'});
  const visibleItems = () => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return ownTemplates;
    return ownTemplates.filter(item => [item.name, item.source, item.genre, item.role_position,
      ...(item.role_functions || []), item.category,
      item.template_type, item.faction_type, item.summary]
      .some(value => String(value || '').toLowerCase().includes(keyword)));
  };
  const syncControls = () => {
    const visible = visibleItems();
    const chosen = visible.filter(item => selected.has(String(item.id))).length;
    selectAll.checked = Boolean(visible.length) && chosen === visible.length;
    selectAll.indeterminate = chosen > 0 && chosen < visible.length;
    count.textContent = `已选 ${selected.size} 个`;
  };
  const draw = () => {
    const visible = visibleItems();
    if (!visible.length) {
      list.replaceChildren(muted('没有匹配的模板。'));
      syncControls();
      return;
    }
    list.replaceChildren(...visible.map(item => {
      const id = String(item.id);
      const box = element('input', {type: 'checkbox', checked: selected.has(id)});
      box.addEventListener('change', () => {
        if (box.checked) selected.add(id);
        else selected.delete(id);
        syncControls();
      });
      const type = item.template_type || item.faction_type || item.role_position || item.category || item.genre || '';
      return element('label', {class: 'template-batch-delete-item'},
        box,
        element('span', {class: 'template-batch-delete-copy'},
          element('strong', {}, item.name || '未命名模板'),
          muted([type, item.source].filter(Boolean).join(' · ') || '未注明来源')));
    }));
    syncControls();
  };
  search.addEventListener('input', () => { query = search.value; draw(); });
  selectAll.addEventListener('change', () => {
    for (const item of visibleItems()) {
      if (selectAll.checked) selected.add(String(item.id));
      else selected.delete(String(item.id));
    }
    draw();
  });
  draw();
  openAction({
    title: `批量删除${config.label}`,
    description: '勾选要删除的模板；只显示当前账号可删除的模板。删除后不可恢复。',
    submit: '删除选中',
    fields: [],
    wide: true,
    extra: stack(
      element('div', {class: 'template-batch-delete-toolbar'}, search,
        element('label', {class: 'template-batch-delete-all'}, selectAll, '全选当前'), count),
      list),
    send: async () => {
      const ids = [...selected];
      if (!ids.length) throw new Error('请先选择要删除的模板。');
      let deleted = 0;
      let failed = 0;
      const queue = [...ids];
      while (queue.length) {
        const batch = queue.splice(0, 6);
        const results = await Promise.allSettled(batch.map(id =>
          api(`${config.endpoint}/${id}`, {method: 'DELETE'})));
        for (const result of results) {
          if (result.status === 'fulfilled') deleted += 1;
          else failed += 1;
        }
      }
      return {deleted, failed};
    },
    success: receipt => {
      void config.load();
      return receipt.failed
        ? `已删除 ${receipt.deleted} 个${config.label}，${receipt.failed} 个删除失败。`
        : `已删除 ${receipt.deleted} 个${config.label}。`;
    },
    after: async () => {},
  });
  $('action-dialog').classList.add('template-batch-delete-dialog');
}

let plotTemplateResults = [];
let plotTemplateSaved = [];
let plotTemplateCreating = false;
let plotTemplateAnalyzing = false;
let plotTemplatePage = 1;
let plotTemplateExpanded = '';
let plotTemplateSelectedId = null;
let plotTemplateDetailId = null;
let plotTemplateSearch = '';
let plotTemplateFilterType = '';
let plotTemplateFilterScope = '';
let plotTemplateFilterFunction = '';
let plotTemplateFilterStage = '';
let plotTemplateFilterWords = '';
let plotTemplateNovel = '';
let plotTemplateInfo = '';
let plotTemplateGenre = '';
let plotTemplateSource = '';
let plotTemplateType = '完整剧情';
let plotTemplateSelected = 0;
const plotTemplatePageSize = 6;
const PLOT_SCOPE_OPTIONS = ['整书主线', '卷级主线', '阶段篇章', '支线副本'];
const PLOT_TEMPLATE_TYPES = ['完整剧情', '开头模板', '过渡模板', '副本探索模板'];
const PLOT_FUNCTION_OPTIONS = ['开局建置', '团队组建', '势力经营', '试炼成长', '公开立威', '赛事夺魁',
  '转折揭秘', '危机反噬', '高潮决战', '收束余波', '感情关系', '日常过渡'];
const PLOT_STAGE_OPTIONS = ['开局', '前期', '中期', '后期', '通用', '卷级'];

function plotTemplateWordCountText(item) {
  const min = Number(item?.expected_words_min) || 0;
  const max = Number(item?.expected_words_max) || 0;
  if (!min && !max) return '未标注';
  const wan = value => `${(value / 10000).toFixed(value % 10000 === 0 ? 0 : 1).replace(/\.0$/, '')} 万`;
  if (min && max && min !== max) return `约 ${wan(min)}—${wan(max)}字`;
  return `约 ${wan(max || min)}字`;
}

function plotTemplateWordCountBucket(item) {
  const min = Number(item?.expected_words_min) || 0;
  const max = Number(item?.expected_words_max) || 0;
  if (!min && !max) return 'unknown';
  const mid = min && max ? (min + max) / 2 : max || min;
  if (mid < 200000) return 'lt20';
  if (mid < 400000) return '20-40';
  if (mid < 800000) return '40-80';
  return '80plus';
}

function plotTemplateNodeView(node) {
  return element('div', {class: 'plot-node'},
    element('div', {class: 'plot-node-head'},
      element('span', {class: 'plot-phase'}, node.phase || '推进'),
      element('strong', {}, node.title || '未命名节点'),
      node.node_level ? pill(node.node_level) : null,
      node.node_function ? pill(node.node_function) : null,
      node.importance ? pill(`节点·${node.importance}`) : null),
    node.summary ? prose(node.summary) : null,
    node.character_motives ? muted(`角色动机：${node.character_motives}`) : null,
    node.goal ? muted(`目标：${node.goal}`) : null,
    node.obstacle ? muted(`阻力：${node.obstacle}`) : null,
    node.cost ? muted(`代价：${node.cost}`) : null,
    node.turn ? muted(`转折：${node.turn}`) : null,
    node.result ? muted(`结果：${node.result}`) : null,
    node.chapter_span ? muted(`章节跨度：${node.chapter_span}`) : null,
    (node.thread_ids || []).length ? muted(`线程：${node.thread_ids.join('、')}`) : null);
}

function plotTemplateThreadList(threads) {
  const items = Array.isArray(threads) ? threads : [];
  if (!items.length) return null;
  return element('div', {class: 'plot-layout-list'}, ...items.map(thread =>
    element('div', {class: 'plot-layout-item'},
      element('div', {class: 'plot-layout-head'},
        element('strong', {}, thread.name || thread.id || '未命名线程'),
        thread.type ? pill(thread.type) : null),
      thread.goal ? muted(`目标：${thread.goal}`) : null,
      thread.current_state ? muted(`当前状态：${thread.current_state}`) : null,
      (thread.active_nodes || []).length ? muted(`活跃节点：${thread.active_nodes.join('、')}`) : null)));
}

function plotTemplateArcList(arcs) {
  const items = Array.isArray(arcs) ? arcs : [];
  if (!items.length) return null;
  return element('div', {class: 'plot-layout-list'}, ...items.map(arc =>
    element('div', {class: 'plot-layout-item'},
      element('div', {class: 'plot-layout-head'},
        element('strong', {}, arc.title || arc.id || '未命名篇章'),
        arc.goal ? muted(`目标：${arc.goal}`) : null),
      arc.entry_state ? muted(`进入状态：${arc.entry_state}`) : null,
      arc.exit_state ? muted(`退出状态：${arc.exit_state}`) : null,
      arc.main_obstacle ? muted(`主要阻力：${arc.main_obstacle}`) : null,
      arc.turning_point ? muted(`转折：${arc.turning_point}`) : null,
      arc.reward ? muted(`回报：${arc.reward}`) : null,
      arc.cost ? muted(`代价：${arc.cost}`) : null,
      (arc.node_ids || []).length ? muted(`节点：${arc.node_ids.join('、')}`) : null)));
}

function plotTemplateFactionList(factions) {
  const items = Array.isArray(factions) ? factions : [];
  if (!items.length) return null;
  return element('div', {class: 'plot-layout-list'},
    ...items.map(faction => element('div', {class: 'plot-layout-item'},
      element('div', {class: 'plot-layout-head'},
        element('strong', {}, faction.name || '未命名势力'),
        faction.role ? pill(faction.role) : null),
      faction.goal ? muted(`目标：${faction.goal}`) : null,
      faction.function ? muted(`剧情作用：${faction.function}`) : null,
      faction.plot_use ? muted(`使用建议：${faction.plot_use}`) : null)));
}

function plotTemplateCastAnalysis(cast) {
  if (!cast || typeof cast !== 'object') return null;
  const groups = Array.isArray(cast.groups) ? cast.groups : [];
  if (!cast.summary && !groups.length) return null;
  return element('div', {class: 'plot-layout-list'},
    cast.summary ? muted(`人数概况：${cast.summary}`) : null,
    ...groups.map(group => element('div', {class: 'plot-layout-item'},
      element('div', {class: 'plot-layout-head'},
        group.role ? pill(group.role) : null,
        element('strong', {}, `${group.count || '若干'}人`)),
      group.function ? muted(`剧情作用：${group.function}`) : null,
      group.plot_use ? muted(`使用建议：${group.plot_use}`) : null)));
}

function plotTemplateCard(item, index = 0, selectable = false) {
  const key = selectable ? `plot-result-${index}` : `plot-${item.id}`;
  const expanded = plotTemplateExpanded === key;
  return element('article', {class: 'plot-template-card', 'aria-expanded': String(expanded),
    click: () => { plotTemplateExpanded = expanded ? '' : key; render(); }},
  element('header', {class: 'plot-template-head'},
    element('div', {}, selectable ? element('input', {type: 'checkbox', checked: true,
      'data-plot-index': String(index), click: event => event.stopPropagation()}) : null,
      element('strong', {}, item.name), item.source ? element('span', {class: 'template-source'}, item.source) : null),
    element('div', {class: 'hero-meta'}, item.template_type ? pill(item.template_type) : null,
      item.genre ? pill(item.genre) : null)),
  element('p', {class: 'template-intro'}, item.summary || '暂无简介'),
  expanded ? stack(
    muted(`剧情范围：${item.plot_scope || '未标注'}；剧情作用：${(item.plot_functions || []).join('、') || '未标注'}；适用范围：${(item.applicable_stages || []).join('、') || '未标注'}`),
    muted(`冲突层级：${item.conflict_scale || '未标注'}；预计正文：${plotTemplateWordCountText(item)}`),
    item.expected_words_basis ? muted(`字数估算依据：${item.expected_words_basis}`) : null,
    item.initiation ? muted(`发起：${item.initiation}`) : null,
    item.progression ? muted(`推进：${item.progression}`) : null,
    item.conflict_construction ? muted(`冲突构造：${item.conflict_construction}`) : null,
    item.foreshadowing ? muted(`伏笔构造：${item.foreshadowing}`) : null,
    item.connections ? muted(`剧情关联（承上启下）：${item.connections}`) : null,
    item.ending ? muted(`结局：${item.ending}`) : null,
    item.faction_analysis?.length ? element('div', {class: 'plot-layout-block'},
      element('div', {class: 'plot-layout-title'}, '出场势力'), plotTemplateFactionList(item.faction_analysis)) : null,
    item.cast_analysis ? element('div', {class: 'plot-layout-block'},
      element('div', {class: 'plot-layout-title'}, '出场人数'), plotTemplateCastAnalysis(item.cast_analysis)) : null,
    item.usage_advice ? muted(`剧情使用建议：${item.usage_advice}`) : null,
    item.analysis ? element('details', {class: 'template-analysis', open: true, click: event => event.stopPropagation()},
      element('summary', {}, '结构分析'), prose(item.analysis)) : null,
    element('div', {class: 'plot-node-list'}, ...(item.nodes || []).map(plotTemplateNodeView)),
    item.id ? element('footer', {class: 'character-template-foot'},
      element('button', {type: 'button', class: 'button danger',
        click: event => { event.stopPropagation(); void deletePlotTemplate(item.id); }}, '删除')) : null)
    : muted('点击卡片查看发起、推进、冲突构造、伏笔构造、剧情关联、结局、出场势力、出场人数和节点分布'));
}

function plotKitCard(item) {
  const type = item.template_type || '完整剧情';
  const tone = {'完整剧情': 'sage', '开头模板': 'rose', '过渡模板': 'sky', '副本探索模板': 'sand'}[type] || 'plain';
  return element('button', {type: 'button', class: `character-kit-card tone-${tone}`,
    click: () => { plotTemplateDetailId = item.id; render(); }},
  element('div', {class: 'character-kit-card-top'},
    element('span', {class: 'character-kit-category'}, type),
    element('span', {class: 'character-kit-shared'}, `${(item.nodes || []).length} 节点`)),
  element('h3', {}, item.name),
  item.source ? element('p', {class: 'character-kit-source'}, item.source) : null,
  element('p', {class: 'character-kit-summary'}, item.summary || '暂无简介'),
  element('div', {class: 'character-kit-tags'},
    item.genre ? element('span', {}, item.genre) : null,
    item.plot_scope ? element('span', {}, item.plot_scope) : null,
    ...(item.applicable_stages || []).slice(0, 2).map(stage => element('span', {}, stage)),
    plotTemplateWordCountText(item) !== '未标注'
      ? element('span', {}, plotTemplateWordCountText(item)) : null));
}

function plotKitDetail(item) {
  if (!item) return muted('模板不存在。');
  const type = item.template_type || '完整剧情';
  const nodes = Array.isArray(item.nodes) ? item.nodes : [];
  const promise = item.promise && typeof item.promise === 'object' ? item.promise : {};
  const tone = {'完整剧情': 'sage', '开头模板': 'rose', '过渡模板': 'sky', '副本探索模板': 'sand'}[type] || 'plain';
  const main = [
    templateDetailSection('剧情概括', item.summary || '暂无简介', true),
    templateDetailSection('读者承诺', promise.text || promise.core_question
      ? [`类型：${promise.type || '未标注'}`, `承诺：${promise.text || '未填写'}`,
        `核心疑问：${promise.core_question || '未填写'}`, `兑现节奏：${promise.payoff_rhythm || '未填写'}`].join('；')
      : null),
    templateDetailSection('剧情分类', [
      `剧情范围：${item.plot_scope || '未标注'}`,
      `剧情作用：${(item.plot_functions || []).join('、') || '未标注'}`,
      `适用阶段：${(item.applicable_stages || []).join('、') || '未标注'}`,
      `冲突层级：${item.conflict_scale || '未标注'}`,
    ].join('；')),
    templateDetailSection('发起', item.initiation),
    templateDetailSection('推进', item.progression),
    templateDetailSection('冲突构造', item.conflict_construction),
    templateDetailSection('伏笔构造', item.foreshadowing),
    templateDetailSection('剧情关联（承上启下）', item.connections),
    templateDetailSection('结局', item.ending),
    templateDetailSection('出场势力', plotTemplateFactionList(item.faction_analysis)),
    templateDetailSection('出场人数', plotTemplateCastAnalysis(item.cast_analysis)),
    templateDetailSection('剧情使用建议', item.usage_advice),
    templateDetailSection('预计正文字数', plotTemplateWordCountText(item)),
    templateDetailSection('字数估算依据', item.expected_words_basis),
    templateDetailSection('结构分析', item.analysis, true),
    templateDetailSection('剧情线程', plotTemplateThreadList(item.story_threads)),
    templateDetailSection('剧情篇章', plotTemplateArcList(item.arcs)),
    templateDetailSection('节点分布', nodes.length
      ? element('div', {class: 'plot-node-list'}, ...nodes.map(plotTemplateNodeView))
      : muted('暂无节点分布'), true),
  ];
  const aside = [
    templateDetailMeta('模板信息', [
      ['模板来源', item.source || '未注明'],
      ['模板类型', type],
      ['题材', item.genre || '未注明'],
      ['剧情范围', item.plot_scope || '未标注'],
      ['适用阶段', (item.applicable_stages || []).join('、') || '未标注'],
      ['冲突层级', item.conflict_scale || '未标注'],
      ['预计正文', plotTemplateWordCountText(item)],
      ['节点数量', `${nodes.length} 个`],
    ]),
  ];
  return templateDetailShell({
    tone, category: type, name: item.name, source: item.source,
    tags: [item.genre ? element('span', {}, item.genre) : null,
      item.plot_scope ? element('span', {}, item.plot_scope) : null,
      plotTemplateWordCountText(item) !== '未标注' ? element('span', {}, plotTemplateWordCountText(item)) : null,
      element('span', {}, `${nodes.length} 个节点`)],
    onBack: () => { plotTemplateDetailId = null; render(); },
    buttons: [button('删除', () => deletePlotTemplate(item.id), 'danger')],
    main, aside,
  });
}

function plotTemplateStats() {
  const nodeCount = plotTemplateSaved.reduce((total, item) => total + (item.nodes || []).length, 0);
  const wordCount = plotTemplateSaved.filter(item => item.expected_words_min || item.expected_words_max).length;
  return element('div', {class: 'character-kit-stats'},
    element('div', {}, element('strong', {}, String(plotTemplateSaved.length).padStart(2, '0')), element('span', {}, '全部模板')),
    element('div', {}, element('strong', {}, String(wordCount).padStart(2, '0')), element('span', {}, '含预计字数')),
    element('div', {}, element('strong', {}, String(nodeCount).padStart(2, '0')), element('span', {}, '关键节点')));
}

function worldTemplateStats() {
  const genres = new Set(worldTemplateSaved.map(item => item.genre || '其他'));
  return element('div', {class: 'character-kit-stats'},
    element('div', {}, element('strong', {}, String(worldTemplateSaved.length).padStart(2, '0')), element('span', {}, '全部模板')),
    element('div', {}, element('strong', {}, String(genres.size).padStart(2, '0')), element('span', {}, '题材分类')),
    element('div', {}, element('strong', {}, String(worldTemplateSaved.filter(item => item.power_core).length).padStart(2, '0')), element('span', {}, '含力量体系')));
}

function factionTemplateStats() {
  const types = new Set(factionTemplateSaved.map(item => item.faction_type || '其他'));
  return element('div', {class: 'character-kit-stats'},
    element('div', {}, element('strong', {}, String(factionTemplateSaved.length).padStart(2, '0')), element('span', {}, '全部势力')),
    element('div', {}, element('strong', {}, String(types.size).padStart(2, '0')), element('span', {}, '势力类型')),
    element('div', {}, element('strong', {}, String(factionTemplateSaved.filter(item => item.enemies).length).padStart(2, '0')), element('span', {}, '含敌对关系')));
}

function plotTemplateSavedPanel() {
  const searchText = plotTemplateSearch.trim().toLowerCase();
  const filtered = plotTemplateSaved.filter(item => {
    if (plotTemplateFilterType && (item.template_type || '完整剧情') !== plotTemplateFilterType) return false;
    if (plotTemplateFilterScope && item.plot_scope !== plotTemplateFilterScope) return false;
    if (plotTemplateFilterFunction
        && !(item.plot_functions || []).includes(plotTemplateFilterFunction)) return false;
    if (plotTemplateFilterStage
        && !(item.applicable_stages || []).includes(plotTemplateFilterStage)) return false;
    if (plotTemplateFilterWords
        && plotTemplateWordCountBucket(item) !== plotTemplateFilterWords) return false;
    return !searchText || [item.name, item.source, item.summary, item.genre, item.template_type]
      .some(value => String(value || '').toLowerCase().includes(searchText));
  });
  const detail = filtered.find(item => item.id === plotTemplateDetailId);
  if (plotTemplateDetailId && detail) return plotKitDetail(detail);
  plotTemplateDetailId = null;
  const pages = Math.max(1, Math.ceil(filtered.length / plotTemplatePageSize));
  plotTemplatePage = Math.min(Math.max(1, plotTemplatePage), pages);
  const rows = filtered.slice((plotTemplatePage - 1) * plotTemplatePageSize,
    plotTemplatePage * plotTemplatePageSize);
  const search = element('input', {class: 'character-kit-search', maxlength: 100,
    value: plotTemplateSearch, placeholder: '搜索剧情、来源或节点'});
  search.addEventListener('change', () => { plotTemplateSearch = search.value; plotTemplatePage = 1; render(); });
  const filterSelect = (label, value, options, setter) => {
    const select = element('select', {class: 'plot-filter-select', 'aria-label': label},
      element('option', {value: ''}, `全部${label}`),
      ...options.map(option => element('option', {value: option, selected: value === option}, option)));
    select.addEventListener('change', () => { setter(select.value); plotTemplatePage = 1; render(); });
    return select;
  };
  const typeSelect = filterSelect('类型', plotTemplateFilterType, PLOT_TEMPLATE_TYPES,
    value => { plotTemplateFilterType = value; });
  const scopeSelect = filterSelect('范围', plotTemplateFilterScope, PLOT_SCOPE_OPTIONS,
    value => { plotTemplateFilterScope = value; });
  const functionSelect = filterSelect('作用', plotTemplateFilterFunction, PLOT_FUNCTION_OPTIONS,
    value => { plotTemplateFilterFunction = value; });
  const stageSelect = filterSelect('阶段', plotTemplateFilterStage, PLOT_STAGE_OPTIONS,
    value => { plotTemplateFilterStage = value; });
  const wordSelect = element('select', {class: 'plot-filter-select', 'aria-label': '字数'},
    element('option', {value: ''}, '全部字数'),
    ...[['lt20', '20 万以下'], ['20-40', '20—40 万'], ['40-80', '40—80 万'],
      ['80plus', '80 万以上'], ['unknown', '未标注']].map(([value, label]) =>
      element('option', {value, selected: plotTemplateFilterWords === value}, label)));
  wordSelect.addEventListener('change', () => {
    plotTemplateFilterWords = wordSelect.value;
    plotTemplatePage = 1;
    render();
  });
  const head = element('div', {class: 'character-kit-head'},
    element('div', {class: 'character-kit-head-top'},
      element('div', {}, element('h2', {}, '剧情模板库'), muted(`已保存 ${plotTemplateSaved.length} 条`)),
      actions(button('＋ 新增剧情模板', () => { plotTemplateCreating = true; render(); }, 'primary'),
        button('批量分析', () => openTemplateBatchDialog('plot'), 'secondary'),
        button('批量删除', () => openTemplateBatchDeleteDialog('plot'), 'secondary',
          !plotTemplateSaved.length))),
    element('div', {class: 'character-kit-search-row plot-filter-row'},
      search, typeSelect, scopeSelect, functionSelect, stageSelect, wordSelect));

  return element('section', {class: 'panel character-kit'}, head,
    rows.length ? element('div', {class: 'character-kit-grid plot-kit-grid'}, ...rows.map(plotKitCard))
      : muted(plotTemplateSaved.length ? '没有符合筛选条件的剧情模板。' : '还没有剧情模板。点右上角「新增剧情模板」输入作品与关键剧情。'),
    element('div', {class: 'template-pager'},
      button('上一页', () => { plotTemplatePage -= 1; render(); }, 'secondary', plotTemplatePage <= 1),
      muted(`第 ${plotTemplatePage} / ${pages} 页`),
      button('下一页', () => { plotTemplatePage += 1; render(); }, 'secondary', plotTemplatePage >= pages)));
}

function plotTemplateCreateView() {
  const novel = element('input', {maxlength: 160, value: plotTemplateNovel, placeholder: '例如：斗破苍穹'});
  novel.addEventListener('input', () => { plotTemplateNovel = novel.value; });
  const genre = element('input', {maxlength: 40, value: plotTemplateGenre, placeholder: '例如：玄幻'});
  genre.addEventListener('input', () => { plotTemplateGenre = genre.value; });
  const source = element('input', {maxlength: 200, value: plotTemplateSource,
    placeholder: '模板来源，例如：斗破苍穹 / 剧情分析'});
  source.addEventListener('input', () => { plotTemplateSource = source.value; });
  const info = element('textarea', {rows: 8, maxlength: 6000,
    placeholder: '可留空：留空会按作品公开设定做通用剧情分析；也可以输入起因、冲突、转折、结局'} , plotTemplateInfo);
  info.addEventListener('input', () => { plotTemplateInfo = info.value; });
  const typeSelect = element('select', {class: 'plot-filter-select', 'aria-label': '模板类型'},
    ...PLOT_TEMPLATE_TYPES.map(value => element('option', {value, selected: plotTemplateType === value}, value)));
  typeSelect.addEventListener('change', () => {
    plotTemplateType = typeSelect.value;
    render();
  });
  return element('div', {class: 'template-workshop template-create-page plot-create-page'}, stack(
    element('div', {class: 'template-create-topbar'},
      element('div', {class: 'template-create-heading'},
        element('h2', {}, '新增剧情模板'),
        muted('提交剧情分析任务，完成后自动保存到剧情模板库。')),
      actions(button('返回模板库', () => { plotTemplateCreating = false; render(); }, 'secondary'),
        button('清空重来', () => {
          plotTemplateNovel = ''; plotTemplateInfo = ''; plotTemplateGenre = '';
          plotTemplateSource = ''; plotTemplateType = '完整剧情'; render();
        }, 'secondary'))),
    element('div', {class: 'template-split'},
      panel('剧情信息', stack(
        element('div', {class: 'template-chat-identity three'},
          element('label', {class: 'control'}, '作品/剧情名称', novel),
          element('label', {class: 'control'}, '题材（可选）', genre),
          element('label', {class: 'control'}, '模板来源', source)),
        element('label', {class: 'control'}, '模板类型', typeSelect),
        element('label', {class: 'control plot-info-field'}, '关键剧情（可留空，留空按公开设定通用分析）', info),
        muted('分析在任务中心运行，可查看思考过程与结果；同一名称与来源再次分析会更新已有模板。'),
        actions(button(plotTemplateAnalyzing ? '正在提交…' : '分析剧情结构',
          () => void analyzePlotTemplates(), 'primary', plotTemplateAnalyzing),
          button('批量分析', () => openTemplateBatchDialog('plot'), 'secondary')))),
      panel('分析说明', stack(
        muted('完成后自动保存 1 个所选类型的剧情模板：完整剧情 / 开头模板 / 过渡模板 / 副本探索模板；剧情分类、预计正文字数、发起、推进、冲突构造、伏笔构造、剧情关联、结局、出场势力、出场人数、剧情使用建议与关键节点。'),
        muted('批量格式（每行一条，字段用｜分隔）：作品/剧情名｜关键剧情｜题材｜模板来源｜模板类型；后三列可留空，类型默认完整剧情。'))))));
}

function plotTemplateView() {
  if (plotTemplateCreating) return plotTemplateCreateView();
  return element('div', {class: 'template-workshop'}, stack(plotTemplateSavedPanel()));
}

async function loadPlotTemplates() {
  try {
    const data = await api('/plot-templates', {filters: {limit: 200}});
    plotTemplateSaved = data.items || [];
  } catch (error) {
    plotTemplateSaved = [];
  }
  if (state.screen === 'plot-templates') render();
}

function openPlotTemplateLibrary() {
  if (!account) return;
  state.screen = 'plot-templates';
  plotTemplateCreating = false;
  render();
  void loadPlotTemplates();
}

async function analyzePlotTemplates() {
  if (plotTemplateAnalyzing) return;
  const novel = plotTemplateNovel.trim();
  if (!novel) { notify('请先填写作品名。', 'error'); return; }
  const info = plotTemplateInfo.trim() || `请按公开设定分析《${novel}》的通用剧情结构。`;
  plotTemplateAnalyzing = true;
  render();
  try {
    const path = '/plot-templates/analyze/tasks';
    const payload = {
      novel, plot_info: info, genre: plotTemplateGenre.trim(),
      source: plotTemplateSource.trim(), template_type: plotTemplateType,
      thinking: requestThinking(state.modelChoice),
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    };
    state.lastTask = {path, payload};
    const job = await post(path, payload);
    plotTemplateCreating = false;
    recordJob(job);
    notify('已提交剧情模板分析任务，完成后自动保存到模板库。');
    void openProgress(job.id);
  } catch (error) {
    notify(`剧情分析提交失败：${error.message}`, 'error');
  } finally {
    plotTemplateAnalyzing = false;
    render();
  }
}

async function savePlotTemplates() {
  const selected = [...plotTemplateResults];
  if (!selected.length) { notify('还没有可保存的剧情模板。', 'error'); return; }
  try {
    const data = await post('/plot-templates', {templates: selected});
    plotTemplateSaved = data.items || [];
    plotTemplateResults = [];
    plotTemplateCreating = false;
    plotTemplateSelected = 0;
    plotTemplatePage = 1;
    plotTemplateExpanded = '';
    notify(data.summary || `已保存 ${selected.length} 个剧情模板。`, '', 3000);
    render();
  } catch (error) {
    notify(`保存失败：${error.message}`, 'error');
  }
}

async function deletePlotTemplate(id) {
  if (!window.confirm('确定删除这个剧情模板吗？')) return;
  try {
    await api(`/plot-templates/${id}`, {method: 'DELETE'});
    notify('剧情模板已删除。', '', 3000);
    await loadPlotTemplates();
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  }
}

let worldTemplateSaved = [];
let worldTemplateCreating = false;
let worldTemplateBusy = false;
let worldTemplateDetailId = null;
let worldTemplateSearch = '';
let worldTemplatePage = 1;
let worldChatMessages = [];
let worldChatDraft = null;
let worldChatName = '';
let worldChatSource = '';
let worldChatMode = '';
let worldThinking = [];
let worldThinkingDone = false;
const worldTemplatePageSize = 6;

function worldTemplateTone(item) {
  const genre = String(item.genre || '');
  if (/都市|现实/.test(genre)) return 'sky';
  if (/科幻|末世/.test(genre)) return 'sand';
  if (/悬疑|灵异/.test(genre)) return 'rose';
  return 'sage';
}

function worldTemplateCard(item) {
  return element('button', {type: 'button', class: `character-kit-card tone-${worldTemplateTone(item)}`,
    click: () => { worldTemplateDetailId = item.id; render(); }},
  element('div', {class: 'character-kit-card-top'},
    element('span', {class: 'character-kit-category'}, item.genre || '世界观'),
    element('span', {class: 'character-kit-shared'}, item.source || '')),
  element('h3', {}, item.name),
  element('p', {class: 'character-kit-summary'}, item.summary || item.core_concept || '暂无简介'),
  element('div', {class: 'character-kit-tags'},
    item.power_core ? element('span', {}, item.power_core.slice(0, 18)) : null,
    item.era ? element('span', {}, item.era.slice(0, 18)) : null));
}

function worldTemplateDetail(item) {
  if (!item) return muted('模板不存在。');
  const summary = item.summary && item.summary !== item.core_concept ? item.summary : '';
  const main = [
    templateDetailSection('核心概念', item.core_concept, true),
    templateDetailSection('世界概括', summary, true),
    templateDetailSection('世界特色', item.special_feature),
    templateDetailSection('时代背景', item.era),
    templateDetailSection('主要地域', item.main_regions),
    templateDetailSection('文明与科技', item.civilization_level),
    templateDetailSection('世界允许', item.allowed),
    templateDetailSection('世界禁止', item.forbidden),
    templateDetailSection('力量体系', item.power_core),
    templateDetailSection('使用条件', item.use_conditions),
    templateDetailSection('代价', item.costs),
    templateDetailSection('失败后果', item.failure_consequences),
    templateDetailSection('反制方式', item.countermeasures),
    templateDetailSection('结构分析', item.analysis, true),
  ];
  const aside = [
    templateDetailMeta('模板信息', [
      ['模板来源', item.source || '未注明'],
      ['题材', item.genre || '未注明'],
    ]),
  ];
  return templateDetailShell({
    tone: worldTemplateTone(item), category: item.genre || '世界观', name: item.name,
    source: item.source, tags: item.genre ? [element('span', {}, item.genre)] : [],
    onBack: () => { worldTemplateDetailId = null; render(); },
    buttons: [button('删除', () => deleteWorldTemplate(item.id), 'danger')],
    main, aside,
  });
}

function worldTemplateLibrary() {
  const searchText = worldTemplateSearch.trim().toLowerCase();
  const filtered = worldTemplateSaved.filter(item => !searchText ||
    [item.name, item.source, item.genre, item.summary].some(value => String(value || '').toLowerCase().includes(searchText)));
  const detail = filtered.find(item => item.id === worldTemplateDetailId);
  if (worldTemplateDetailId && detail) return worldTemplateDetail(detail);
  worldTemplateDetailId = null;
  const pages = Math.max(1, Math.ceil(filtered.length / worldTemplatePageSize));
  worldTemplatePage = Math.min(Math.max(1, worldTemplatePage), pages);
  const rows = filtered.slice((worldTemplatePage - 1) * worldTemplatePageSize, worldTemplatePage * worldTemplatePageSize);
  const search = element('input', {class: 'character-kit-search', maxlength: 100, value: worldTemplateSearch,
    placeholder: '搜索世界、来源、题材或规则'});
  search.addEventListener('change', () => { worldTemplateSearch = search.value; worldTemplatePage = 1; render(); });
  const genres = new Set(worldTemplateSaved.map(item => item.genre || '其他'));
  const head = element('div', {class: 'character-kit-head'},
    element('div', {class: 'character-kit-head-top'},
      element('div', {}, element('h2', {}, '世界观模板库'), muted(`已保存 ${worldTemplateSaved.length} 个`)),
      actions(button('批量分析', () => openTemplateBatchDialog('world'), 'secondary'),
        button('＋ 新增世界观模板', startWorldTemplateChat, 'primary'),
        button('批量删除', () => openTemplateBatchDeleteDialog('world'), 'secondary',
          !worldTemplateSaved.length))),
    search);

  return element('section', {class: 'panel character-kit'}, head,
    rows.length ? element('div', {class: 'character-kit-grid'}, ...rows.map(worldTemplateCard))
      : muted(worldTemplateSaved.length ? '没有符合筛选条件的世界观模板。' : '还没有世界观模板。点右上角「新增世界观模板」开始整理。'),
    element('div', {class: 'template-pager'},
      button('上一页', () => { worldTemplatePage -= 1; render(); }, 'secondary', worldTemplatePage <= 1),
      muted(`第 ${worldTemplatePage} / ${pages} 页`),
      button('下一页', () => { worldTemplatePage += 1; render(); }, 'secondary', worldTemplatePage >= pages)));
}

function templateThinkingBlock(lines) {
  if (!lines || !lines.length) return null;
  return element('div', {class: 'template-thinking'},
    element('div', {class: 'template-thinking-head'}, element('span', {class: 'spinner'}), '正在整理'),
    ...lines.map((line, index) => element('div', {class: 'template-thinking-step'},
      element('span', {}, String(index + 1).padStart(2, '0')), element('p', {}, line))));
}

function worldTemplateSummary() {
  const item = worldChatDraft;
  if (!item) return stack(
    worldTemplateBusy ? templateThinkingBlock(worldThinking) : null,
    muted('左侧继续描述世界，右侧会实时整理规则、力量、代价与限制。'),
    element('div', {class: 'template-summary-empty'}, '等待世界观信息'));
  return stack(
    worldTemplateBusy ? templateThinkingBlock(worldThinking) : null,
    element('div', {class: 'hero-meta'}, pill('世界观'), item.genre ? pill(item.genre) : null,
      item.source ? pill(item.source) : null),
    element('h3', {class: 'template-summary-name'}, item.name || '未命名世界'),
    item.core_concept ? prose(item.core_concept) : null,
    item.power_core ? muted(`力量体系：${item.power_core}`) : null,
    item.costs ? muted(`代价：${item.costs}`) : null,
    item.forbidden ? muted(`禁止：${item.forbidden}`) : null,
    item.analysis ? element('details', {class: 'template-analysis', open: true},
      element('summary', {}, '结构分析'), prose(item.analysis)) : null,
    actions(button('保存世界观模板', saveWorldTemplateDraft, 'primary')));
}

function worldTemplateCreateView() {
  const name = element('input', {id: 'world-chat-name', maxlength: 160, value: worldChatName, placeholder: '世界/作品名称'});
  name.addEventListener('input', () => { worldChatName = name.value; });
  const source = element('input', {id: 'world-chat-source', maxlength: 200, value: worldChatSource, placeholder: '模板来源'});
  source.addEventListener('input', () => { worldChatSource = source.value; });
  const mode = element('select', {id: 'world-chat-mode'},
    ...['规则体系', '地理生态', '势力结构', '力量代价', '历史文明', '综合'].map(value =>
      element('option', {value, selected: value === (worldChatMode || '综合')}, value)));
  mode.addEventListener('change', () => { worldChatMode = mode.value; });
  const messages = element('div', {class: 'template-chat-messages', id: 'world-chat-messages'},
    ...worldChatMessages.map(message => element('div', {class: `template-message ${message.role}`},
      element('span', {class: 'template-message-role'}, message.role === 'user' ? '你' : '世界观整理师'),
      prose(message.content))));
  const input = element('textarea', {id: 'world-chat-input', rows: 3, maxlength: 3000,
    placeholder: '继续补充：世界规则、力量代价、地理、势力或你想要的氛围'});
  const composer = element('form', {class: 'template-chat-composer'}, input,
    element('button', {type: 'submit', class: 'button primary', disabled: worldTemplateBusy},
      worldTemplateBusy ? '正在整理…' : '发送并更新总结'));
  composer.addEventListener('submit', event => { event.preventDefault(); void sendWorldTemplateChat(); });
  return element('div', {class: 'template-workshop template-create-page'}, stack(
    element('div', {class: 'template-create-topbar'},
      element('div', {class: 'template-create-heading'}, element('h2', {}, '新增世界观模板')),
      actions(!worldChatMessages.some(message => message.role === 'user')
          ? button('开始通用分析', () => void startWorldTemplateAnalysis(), 'primary', worldTemplateBusy)
          : null,
        button('返回模板库', () => { worldTemplateCreating = false; render(); }, 'secondary'),
        button('清空重来', () => { worldChatMessages = []; worldChatDraft = null; startWorldTemplateChat(); }, 'secondary'))),
    element('div', {class: 'template-split'},
      panel('对话历史', stack(
        element('div', {class: 'template-chat-identity three'},
          element('label', {class: 'control'}, '小说名称', name),
          element('label', {class: 'control'}, '分析方法', mode),
          element('label', {class: 'control'}, '模板来源', source)),
        messages, composer)),
      panel('实时总结', element('div', {class: 'plot-summary-scroll'}, worldTemplateSummary()),
        worldTemplateBusy ? '整理中' : (worldChatDraft ? '已完成' : '等待输入'),
        actions(button('思考过程', showWorldThinking, 'secondary', !worldThinking.length))))));
}

function worldTemplateLibraryPage() {
  return worldTemplateCreating ? worldTemplateCreateView() : worldTemplateLibrary();
}

function worldChatScroll() {
  requestAnimationFrame(() => {
    const box = $('world-chat-messages');
    if (box) box.scrollTop = box.scrollHeight;
  });
}

function showWorldThinking() {
  openAction({
    title: '思考过程',
    description: '本次模板整理使用的分析步骤与切入角度。',
    submit: '关闭',
    fields: [],
    extra: stack(
      muted(`小说：${worldChatName || '未填写'} · 分析方法：${worldChatMode || '综合'}`),
      ...worldThinking.map((line, index) => element('div', {class: 'template-thinking-step'},
        element('span', {}, String(index + 1).padStart(2, '0')), element('p', {}, line))),
      worldThinkingDone ? muted('整理已完成。') : muted('仍在整理中。')),
    send: async () => ({}),
    success: () => ' ',
  });
}

function startWorldTemplateChat() {
  worldTemplateCreating = true;
  worldThinking = [];
  worldThinkingDone = false;
  if (!worldChatMessages.length) {
    worldChatMessages = [{role: 'assistant',
      content: '先填写小说名称并选择分析方法；我会按“规则体系/地理生态/势力结构/力量代价”等角度拆解原著世界观，你也可以继续追问补充。'}];
  }
  render();
  worldChatScroll();
}

async function startWorldTemplateAnalysis() {
  if (worldTemplateBusy) return;
  if (!worldChatName.trim()) { notify('请先填写小说/世界名称。', 'error'); return; }
  if (worldChatMessages.some(message => message.role === 'user')) return;
  const mode = worldChatMode || '综合';
  await sendWorldTemplateChat(`请先按「${mode}」对《${worldChatName}》做一轮通用世界观构造分析。`);
}

async function sendWorldTemplateChat(contentOverride = null) {
  if (worldTemplateBusy) return;
  const text = contentOverride ?? ($('world-chat-input')?.value.trim() || '');
  if (!text) { notify('请先输入要补充的世界观信息。', 'error'); return; }
  worldChatName = $('world-chat-name')?.value.trim() || worldChatName;
  worldChatSource = $('world-chat-source')?.value.trim() || worldChatSource;
  if (!worldChatName) { notify('请先填写世界/作品名称。', 'error'); return; }
  worldChatMessages.push({role: 'user', content: text});
  worldThinking = [
    `读取「${worldChatName}」与「${worldChatMode || '综合'}」分析目标`,
    '在模型知识中定位原著世界设定',
    `按「${worldChatMode || '综合'}」拆解规则、力量、代价与限制`,
    '整理为可保存的世界观模板',
  ];
  worldThinkingDone = false;
  worldTemplateBusy = true;
  render();
  worldChatScroll();
  try {
    const result = await post('/world-templates/chat', {
      name: worldChatName, source: worldChatSource, analysis_mode: worldChatMode || '综合',
      messages: worldChatMessages,
      template: worldChatDraft, ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    worldChatMessages.push({role: 'assistant', content: result.reply});
    if (result.template) worldChatDraft = {...(worldChatDraft || {}), ...result.template};
    worldThinkingDone = true;
  } catch (error) {
    notify(`世界观整理失败：${error.message}`, 'error');
  } finally {
    worldTemplateBusy = false;
    render();
    worldChatScroll();
  }
}

async function saveWorldTemplateDraft() {
  if (!worldChatDraft) { notify('还没有可保存的世界观总结。', 'error'); return; }
  try {
    const data = await post('/world-templates', {templates: [worldChatDraft]});
    worldTemplateSaved = data.items || [];
    worldTemplateCreating = false;
    worldChatMessages = [];
    worldChatDraft = null;
    worldTemplatePage = 1;
    notify(data.summary || '世界观模板已保存。', '', 3000);
    render();
  } catch (error) {
    notify(`保存失败：${error.message}`, 'error');
  }
}

async function loadWorldTemplates() {
  try {
    const data = await api('/world-templates', {filters: {limit: 200}});
    worldTemplateSaved = data.items || [];
  } catch (error) { worldTemplateSaved = []; }
  if (state.screen === 'world-templates') render();
}

function openWorldTemplateLibrary() {
  if (!account) return;
  state.screen = 'world-templates';
  render();
  void loadWorldTemplates();
}

async function deleteWorldTemplate(id) {
  if (!window.confirm('确定删除这个世界观模板吗？')) return;
  try {
    await api(`/world-templates/${id}`, {method: 'DELETE'});
    notify('世界观模板已删除。', '', 3000);
    await loadWorldTemplates();
  } catch (error) { notify(`删除失败：${error.message}`, 'error'); }
}

let factionTemplateSaved = [];
let factionTemplateCreating = false;
let factionTemplateBusy = false;
let factionTemplateDetailId = null;
let factionTemplateSearch = '';
let factionTemplateSourceFilter = new Set();
let factionTemplatePage = 1;
let factionChatMessages = [];
let factionChatDraft = null;
let factionChatName = '';
let factionChatSource = '';
let factionChatGoal = '';
let factionThinking = [];
let factionThinkingDone = false;
const factionTemplatePageSize = 6;
const factionTemplateTypes = ['宗门', '家族', '王朝', '组织', '商盟', '军队', '其他'];

function factionTemplateTone(item) {
  const type = item.faction_type || '其他';
  return {'宗门': 'sage', '家族': 'sand', '王朝': 'rose', '组织': 'sky',
    '商盟': 'sand', '军队': 'rose'}[type] || 'plain';
}

function factionTemplateCard(item) {
  return element('button', {type: 'button', class: `character-kit-card tone-${factionTemplateTone(item)}`,
    click: () => { factionTemplateDetailId = item.id; render(); }},
  element('div', {class: 'character-kit-card-top'},
    element('span', {class: 'character-kit-category'}, item.faction_type || '势力'),
    element('span', {class: 'character-kit-shared'}, item.source || '')),
  element('h3', {}, item.name),
  element('p', {class: 'character-kit-summary'}, item.summary || item.goal || '暂无简介'),
  element('div', {class: 'character-kit-tags'},
    ...(item.alignment ? [element('span', {}, `立场：${item.alignment}`)] : []),
    ...(item.behavior ? [element('span', {}, item.behavior)] : []),
    ...(item.enemies ? [element('span', {}, `敌对：${item.enemies.slice(0, 12)}`)] : []),
    ...(item.allies ? [element('span', {}, `盟友：${item.allies.slice(0, 12)}`)] : [])));
}

function factionTemplateDetail(item) {
  if (!item) return muted('模板不存在。');
  const members = Array.isArray(item.members) ? item.members : [];
  const memberContent = members.length
    ? element('div', {class: 'template-meta'}, ...members.map(name =>
      element('button', {type: 'button', class: 'faction-link', title: '查看角色模板',
        click: () => void openCharacterTemplateByName(name, item.source)}, name)))
    : muted('暂无成员档案');
  const main = [
    templateDetailSection('势力概括', item.summary, true),
    templateDetailSection('势力目标', item.goal),
    templateDetailSection('理念与规矩', item.doctrine),
    templateDetailSection('资源', item.resources),
    templateDetailSection('地盘', item.territory),
    templateDetailSection('组织结构', item.structure
      ? element('pre', {class: 'faction-structure-tree'}, item.structure) : null),
    templateDetailSection('历史', item.history),
    templateDetailSection('盟友', item.allies),
    templateDetailSection('敌人', item.enemies),
    templateDetailSection('核心冲突', item.conflict),
    templateDetailSection('成员档案', memberContent, true),
    templateDetailSection('结构分析', item.analysis, true),
  ];
  const aside = [
    templateDetailMeta('模板信息', [
      ['模板来源', item.source || '未注明'],
      ['势力类型', item.faction_type || '其他'],
      ['势力立场', item.alignment || '未标注'],
      ['行事方式', item.behavior || '未标注'],
      ['题材', item.genre || '未注明'],
    ]),
  ];
  return templateDetailShell({
    tone: factionTemplateTone(item), category: item.faction_type || '势力', name: item.name,
    source: item.source,
    tags: [item.genre ? element('span', {}, item.genre) : null,
      item.alignment ? element('span', {}, item.alignment) : null,
      item.behavior ? element('span', {}, item.behavior) : null,
      element('span', {}, `成员 ${members.length}`)],
    onBack: () => { factionTemplateDetailId = null; render(); },
    buttons: [button('删除', () => deleteFactionTemplate(item.id), 'danger')],
    main, aside,
  });
}

function factionTemplateLibrary() {
  const searchText = factionTemplateSearch.trim().toLowerCase();
  const filtered = factionTemplateSaved.filter(item => {
    if (factionTemplateSourceFilter.size &&
        !factionTemplateSourceFilter.has(item.source || '未注明')) return false;
    return !searchText || [item.name, item.source, item.summary, item.faction_type, item.alignment,
      item.behavior, item.goal, item.enemies]
      .some(value => String(value || '').toLowerCase().includes(searchText));
  });
  const detail = filtered.find(item => item.id === factionTemplateDetailId);
  if (factionTemplateDetailId && detail) return factionTemplateDetail(detail);
  factionTemplateDetailId = null;
  const pages = Math.max(1, Math.ceil(filtered.length / factionTemplatePageSize));
  factionTemplatePage = Math.min(Math.max(1, factionTemplatePage), pages);
  const rows = filtered.slice((factionTemplatePage - 1) * factionTemplatePageSize,
    factionTemplatePage * factionTemplatePageSize);
  const sources = [...new Set(factionTemplateSaved.map(item => item.source || '未注明'))];
  const search = element('input', {class: 'character-kit-search', maxlength: 100,
    value: factionTemplateSearch, placeholder: '搜索势力、来源、类型、立场或目标'});
  search.addEventListener('change', () => { factionTemplateSearch = search.value; factionTemplatePage = 1; render(); });
  const filters = element('div', {class: 'template-filters'},
    characterTemplateMultiFilter('作品', sources.map(value => [value, value]), factionTemplateSourceFilter,
      () => { factionTemplatePage = 1; render(); }));
  const head = element('div', {class: 'character-kit-head'},
    element('div', {class: 'character-kit-head-top'},
      element('div', {}, element('h2', {}, '势力模板库'), muted(`已保存 ${factionTemplateSaved.length} 个`)),
      actions(button('批量分析', () => openTemplateBatchDialog('faction'), 'secondary'),
        button('＋ 新增势力模板', startFactionTemplateChat, 'primary'),
        button('批量删除', () => openTemplateBatchDeleteDialog('faction'), 'secondary',
          !factionTemplateSaved.length))),
    element('div', {class: 'character-kit-search-row'}, search, filters));

  return element('section', {class: 'panel character-kit'}, head,
    rows.length ? element('div', {class: 'character-kit-grid'}, ...rows.map(factionTemplateCard))
      : muted(factionTemplateSaved.length ? '没有符合筛选条件的势力模板。' : '还没有势力模板。点右上角「新增势力模板」开始整理。'),
    element('div', {class: 'template-pager'},
      button('上一页', () => { factionTemplatePage -= 1; render(); }, 'secondary', factionTemplatePage <= 1),
      muted(`第 ${factionTemplatePage} / ${pages} 页`),
      button('下一页', () => { factionTemplatePage += 1; render(); }, 'secondary', factionTemplatePage >= pages)));
}

function factionTemplateSummary() {
  const item = factionChatDraft;
  if (!item) return stack(
    factionTemplateBusy ? templateThinkingBlock(factionThinking) : null,
    muted('左侧继续描述势力，右侧会实时整理目标、理念、资源、结构和外部冲突。'),
    element('div', {class: 'template-summary-empty'}, '等待势力信息'));
  return stack(
    factionTemplateBusy ? templateThinkingBlock(factionThinking) : null,
    element('div', {class: 'hero-meta'}, pill(item.faction_type || '势力'), item.genre ? pill(item.genre) : null,
      item.alignment ? pill(item.alignment) : null, item.behavior ? pill(item.behavior) : null,
      item.source ? pill(item.source) : null),
    element('h3', {class: 'template-summary-name'}, item.name || '未命名势力'),
    item.summary ? prose(item.summary) : null,
    item.members?.length ? muted(`成员：${item.members.join('、')}`) : null,
    item.goal ? muted(`目标：${item.goal}`) : null,
    item.resources ? muted(`资源：${item.resources}`) : null,
    item.enemies ? muted(`敌人：${item.enemies}`) : null,
    item.analysis ? element('details', {class: 'template-analysis', open: true},
      element('summary', {}, '结构分析'), prose(item.analysis)) : null,
    actions(button('保存势力模板', saveFactionTemplateDraft, 'primary')));
}

function factionTemplateCreateView() {
  const name = element('input', {id: 'faction-chat-name', maxlength: 160, value: factionChatName, placeholder: '势力名称'});
  name.addEventListener('input', () => { factionChatName = name.value; });
  const source = element('input', {id: 'faction-chat-source', maxlength: 200, value: factionChatSource, placeholder: '模板来源'});
  source.addEventListener('input', () => { factionChatSource = source.value; });
  const goal = element('select', {id: 'faction-chat-goal'},
    ...['势力生态', '权力结构', '资源争夺', '阵营冲突', '组织历史', '综合'].map(value =>
      element('option', {value, selected: value === (factionChatGoal || '综合')}, value)));
  goal.addEventListener('change', () => { factionChatGoal = goal.value; });
  const messages = element('div', {class: 'template-chat-messages', id: 'faction-chat-messages'},
    ...factionChatMessages.map(message => element('div', {class: `template-message ${message.role}`},
      element('span', {class: 'template-message-role'}, message.role === 'user' ? '你' : '势力整理师'),
      prose(message.content))));
  const input = element('textarea', {id: 'faction-chat-input', rows: 3, maxlength: 3000,
    placeholder: '继续补充：势力目标、资源、地盘、结构、历史、盟友或敌人'});
  const composer = element('form', {class: 'template-chat-composer'}, input,
    element('button', {type: 'submit', class: 'button primary', disabled: factionTemplateBusy},
      factionTemplateBusy ? '正在整理…' : '发送并更新总结'));
  composer.addEventListener('submit', event => { event.preventDefault(); void sendFactionTemplateChat(); });
  return element('div', {class: 'template-workshop template-create-page'}, stack(
    element('div', {class: 'template-create-topbar'},
      element('div', {class: 'template-create-heading'}, element('h2', {}, '新增势力模板')),
      actions(!factionChatMessages.some(message => message.role === 'user')
          ? button('开始通用分析', () => void startFactionTemplateAnalysis(), 'primary', factionTemplateBusy)
          : null,
        button('返回模板库', () => { factionTemplateCreating = false; render(); }, 'secondary'),
        button('清空重来', () => { factionChatMessages = []; factionChatDraft = null; startFactionTemplateChat(); }, 'secondary'))),
    element('div', {class: 'template-split'},
      panel('对话历史', stack(
        element('div', {class: 'template-chat-identity three'},
          element('label', {class: 'control'}, '小说/势力名称', name),
          element('label', {class: 'control'}, '切入目标', goal),
          element('label', {class: 'control'}, '模板来源', source)),
        messages, composer)),
      panel('实时总结', element('div', {class: 'plot-summary-scroll'}, factionTemplateSummary()),
        factionTemplateBusy ? '整理中' : (factionChatDraft ? '已完成' : '等待输入'),
        actions(button('思考过程', showFactionThinking, 'secondary', !factionThinking.length))))));
}

function factionTemplateLibraryPage() {
  return factionTemplateCreating ? factionTemplateCreateView() : factionTemplateLibrary();
}

function showFactionThinking() {
  openAction({
    title: '思考过程',
    description: '本次势力模板整理使用的分析步骤与切入角度。',
    submit: '关闭',
    fields: [],
    extra: stack(
      muted(`势力：${factionChatName || '未填写'} · 切入目标：${factionChatGoal || '综合'}`),
      ...factionThinking.map((line, index) => element('div', {class: 'template-thinking-step'},
        element('span', {}, String(index + 1).padStart(2, '0')), element('p', {}, line))),
      factionThinkingDone ? muted('整理已完成。') : muted('仍在整理中。')),
    send: async () => ({}),
    success: () => ' ',
  });
}

function startFactionTemplateChat() {
  factionTemplateCreating = true;
  factionThinking = [];
  factionThinkingDone = false;
  if (!factionChatMessages.length) {
    factionChatMessages = [{role: 'assistant',
      content: '填写小说/势力名称和切入目标即可；我会依据原著的公开设定整理势力结构，不需要你提供原著资料。'}];
  }
  render();
}

async function startFactionTemplateAnalysis() {
  if (factionTemplateBusy) return;
  if (!factionChatName.trim()) { notify('请先填写小说/势力名称。', 'error'); return; }
  if (factionChatMessages.some(message => message.role === 'user')) return;
  const goal = factionChatGoal || '综合';
  await sendFactionTemplateChat(`请先按「${goal}」对《${factionChatName}》做一轮通用势力构造分析。`);
}

async function sendFactionTemplateChat(contentOverride = null) {
  if (factionTemplateBusy) return;
  const text = contentOverride ?? ($('faction-chat-input')?.value.trim() || '');
  if (!text) { notify('请先输入要补充的势力信息。', 'error'); return; }
  factionChatName = $('faction-chat-name')?.value.trim() || factionChatName;
  factionChatSource = $('faction-chat-source')?.value.trim() || factionChatSource;
  if (!factionChatName) { notify('请先填写势力名称。', 'error'); return; }
  factionChatMessages.push({role: 'user', content: text});
  factionThinking = [
    `读取「${factionChatName}」与「${factionChatGoal || '综合'}」切入目标`,
    '定位原著中的势力关系、资源与关键事件',
    '拆解目标、理念、资源、结构、历史与外部冲突',
    '整理为可保存的势力模板',
  ];
  factionThinkingDone = false;
  factionTemplateBusy = true;
  render();
  try {
    const result = await post('/faction-templates/chat', {
      name: factionChatName, source: factionChatSource,
      cut_in_goal: factionChatGoal || '综合',
      messages: factionChatMessages,
      template: factionChatDraft, ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    factionChatMessages.push({role: 'assistant', content: result.reply});
    if (result.template) factionChatDraft = {...(factionChatDraft || {}), ...result.template};
    factionThinkingDone = true;
  } catch (error) { notify(`势力整理失败：${error.message}`, 'error'); }
  finally { factionTemplateBusy = false; render(); }
}

async function saveFactionTemplateDraft() {
  if (!factionChatDraft) { notify('还没有可保存的势力总结。', 'error'); return; }
  try {
    const data = await post('/faction-templates', {templates: [factionChatDraft]});
    factionTemplateSaved = data.items || [];
    factionTemplateCreating = false;
    factionChatMessages = [];
    factionChatDraft = null;
    factionTemplatePage = 1;
    notify(data.summary || '势力模板已保存。', '', 3000);
    render();
  } catch (error) { notify(`保存失败：${error.message}`, 'error'); }
}

async function loadFactionTemplates() {
  try {
    const data = await api('/faction-templates', {filters: {limit: 200}});
    factionTemplateSaved = data.items || [];
  } catch (error) { factionTemplateSaved = []; }
  if (state.screen === 'faction-templates') render();
}

function openFactionTemplateLibrary() {
  if (!account) return;
  state.screen = 'faction-templates';
  render();
  void loadFactionTemplates();
}

async function deleteFactionTemplate(id) {
  if (!window.confirm('确定删除这个势力模板吗？')) return;
  try {
    await api(`/faction-templates/${id}`, {method: 'DELETE'});
    notify('势力模板已删除。', '', 3000);
    await loadFactionTemplates();
  } catch (error) { notify(`删除失败：${error.message}`, 'error'); }
}

function characterView() {
  const outlineId = state.characterOutlineId || state.outlines[0]?.id;
  const hasProtagonists = (state.characters || []).some(row => row.role.startsWith('主角'));
  const version = element('select', {'aria-label': '配角生成使用的大纲版本',
    change: (event) => { state.characterOutlineId = Number(event.target.value); state.characterProfiles = null; void loadCharacters(); }},
    state.outlines.map(row => element('option', {value: row.id, selected: row.id === outlineId}, `大纲 v${row.version_no}`)));
  const controls = panel(readOnlyProject() ? '角色档案浏览' : '角色生成智能体', stack(
    muted(readOnlyProject() ? '选择大纲版本查看各卷角色档案及正文进度。' : '世界观生成后会自动建立一位男主、一位女主及第一卷阶段档案；此后只能按大纲补充配角。'),
    actions(!hasProtagonists ? mutationButton('生成男女主', coreCharacterDialog, 'primary', state.busy || state.worlds.length !== 1) : null,
      state.outlines.length ? version : null,
      mutationButton('根据大纲补充配角', () => supportingCharacterDialog(), 'secondary', state.busy || !state.outlines.length || state.worlds.length !== 1),
      mutationButton('重新生成角色档案', characterRegeneratePicker, 'secondary', state.busy || !(state.characters || []).length),
      mutationButton('新增角色关系', () => characterRelationshipDialog(), 'secondary', state.busy || (state.characters || []).length < 2),
      mutationButton('新建势力', createFactionDialog, 'secondary', state.busy || state.worlds.length !== 1),
      button('角色模板库', openCharacterTemplateLibrary, 'secondary', state.busy),
      button('刷新角色', loadCharacters, 'secondary', state.characterLoading)),
    muted('正文生成和重写只保存正文；批量生成会在每章正文保存后立即分析该章人物进展。也可打开已保存章节单独分析；手动修改正文会清除该章旧进展，需重新分析。'),
    state.worlds.length !== 1 ? muted('请先设置唯一的当前世界观。') : null,
    !state.outlines.length ? muted('生成大纲后即可补充剧情配角。') : null));
  if (state.characterError) return stack(controls, empty('角色读取失败', state.characterError, button('重试', loadCharacters)));
  if (state.characters === null) return stack(controls, muted('正在读取角色…'));
  if (!state.characters.length) return stack(controls, empty('尚未建立角色', '生成世界观时会自动创建男女主；也可在这里生成男女主，再按大纲补充配角。'));
  const pageSize = 3;
  const totalPages = Math.max(1, Math.ceil(state.characters.length / pageSize));
  const pageNo = Math.min(Math.max(1, Number(state.characterPage) || 1), totalPages);
  const cards = element('div', {class: 'compact-card-grid'}, ...state.characters.slice((pageNo - 1) * pageSize, pageNo * pageSize).map(row =>
    element('button', {type: 'button', class: 'compact-card', click: () => characterDetailDialog(row)},
      element('strong', {}, row.name),
      element('span', {class: 'compact-card-meta'}, pill(row.role),
        row.faction_id ? pill((state.factions || []).find(faction => faction.id === row.faction_id)?.name || '所属势力') : null),
      element('small', {}, row.summary || '点击查看角色档案'))));
  return stack(controls, panel(`角色档案 · ${state.characters.length} 位`, cards, null,
    actions(totalPages > 1 ? button('上一页', () => { state.characterPage = Math.max(1, pageNo - 1); render(); },
      'secondary', pageNo <= 1) : null,
    totalPages > 1 ? element('span', {class: 'muted'}, `第 ${pageNo} / ${totalPages} 页`) : null,
    totalPages > 1 ? button('下一页', () => { state.characterPage = Math.min(totalPages, pageNo + 1); render(); },
      'secondary', pageNo >= totalPages) : null,
    button('关系网', () => overviewParameterDialog('角色关系网', characterTreeView()), 'secondary'),
    button('势力树', () => overviewParameterDialog('势力树', factionTreeView()), 'secondary'))));
}

function profileProgress(progress) {
  if (!progress?.planned_chapters) return '当前写作进度：本卷尚未规划章节；档案内容为大纲计划。';
  return `当前写作进度：本卷 ${progress.planned_chapters} 章中有 ${progress.written_chapters} 章已保存正文` +
    `${progress.last_written_chapter ? `，最近写到第 ${progress.last_written_chapter} 章` : ''}。正文数量不代表角色阶段结果已发生。`;
}

async function loadOutline(id, preferredVolume) {
  const token = key('outline');
  key('volume');
  Object.assign(state, {outlines: state.outlines || [], outline: null, volumes: null, volume: null,
    beats: null, volumeCast: null, volumeChapters: null, outlineError: null});
  render();
  try {
    let outlines = [...(state.outlines || [])];
    if (id && !outlines.some(row => row.id === id)) {
      const row = await api(`/outlines/${id}`);
      outlines = [row, ...outlines];
    }
    const byNumber = new Map();
    for (const outline of outlines) {
      const rows = await allRows('/outline-volumes', {outline_id: outline.id});
      for (const row of rows) {
        const number = Number(row.volume_number);
        if (!byNumber.has(number)) byNumber.set(number, row);
      }
    }
    if (!current('outline', token)) return;
    const volumes = [...byNumber.values()].sort((left, right) =>
      Number(left.volume_number) - Number(right.volume_number));
    state.outlines = outlines;
    state.outline = outlines.find(row => row.id === id) || outlines[0] || null;
    state.volumes = volumes;
    state.volume = null;
    render();
    // 默认选中指定卷或第一卷，让右栏一进页面就有内容。
    const target = volumes.find(row => row.id === preferredVolume) ?? volumes[0];
    if (target) await loadVolume(target.id);
  } catch (error) {
    if (current('outline', token)) {
      state.outlineError = error.message;
      render();
    }
  }
}

async function loadVolume(id) {
  const token = key('volume');
  Object.assign(state, {volume: state.volumes.find((item) => item.id === id), beats: null, volumeCast: null,
    volumeChapters: null, volumeError: null});
  render();
  try {
    const [beats, cast, characters, chapters] = await Promise.all([
      allRows('/plot-beats', {volume_id: id}), allRows('/volume-characters', {volume_id: id}),
      allRows('/characters', {project_id: state.project.id}), allRows('/chapters', {volume_id: id})]);
    if (current('volume', token)) {
      state.beats = beats;
      state.characters = characters;
      state.volumeCast = cast.map(row => ({...row, name: characters.find(person => person.id === row.character_id)?.name || '角色已移除'}));
      state.volumeChapters = chapters;
    }
  } catch (error) {
    // A failed read must not hide the planning entry: fall back to no chapter data.
    if (current('volume', token)) { state.volumeError = error.message; state.volumeChapters = []; }
  } finally { if (current('volume', token)) render(); }
}

// 分卷 → 大纲的索引：章节只存 volume_id，靠它推出所属卷与大纲版本。
async function ensureVolumeIndex() {
  if (state.volumeIndex) return state.volumeIndex;
  const index = new Map();
  try {
    for (const outline of state.outlines || []) {
      const rows = await allRows('/outline-volumes', {outline_id: outline.id});
      for (const row of rows) index.set(row.id, {...row, outline_id: outline.id, outline_version: outline.version_no});
    }
  } catch (error) {
    // 分卷索引只用于展示章节所属卷与自动匹配大纲，读取失败不应挡住正文/核对页。
  }
  state.volumeIndex = index;
  return index;
}

function chapterVolume(row) {
  return row?.volume_id != null ? state.volumeIndex?.get(row.volume_id) || null : null;
}

async function openOutlineVolume(volumeId) {
  await activate('outline');
  if ((state.volumes || []).some(row => row.id === volumeId)) await loadVolume(volumeId);
}

function consistencyOutlineMatch(selected) {
  const versions = new Map();
  let missing = 0;
  for (const row of selected) {
    const volume = chapterVolume(row);
    if (volume) versions.set(volume.outline_id, volume.outline_version);
    else missing += 1;
  }
  const mixed = versions.size > 1;
  const labels = [...versions.values()].map(version => `v${version}`).join('、');
  let label = '';
  if (versions.size === 1) label = `将对照：大纲 ${labels}（按所选章节的分卷自动匹配）`;
  else if (mixed) label = `所选章节分别来自大纲 ${labels}`;
  else if (selected.length) label = `所选章节尚未绑定分卷，将对照最新大纲 v${state.outlines[0]?.version_no ?? ''}`;
  if (missing && versions.size) label += `；其中 ${missing} 章未绑定分卷`;
  return {versions, mixed, missing, label};
}

function planBriefOf(volume) {
  const raw = volume?.plan_brief;
  if (!raw) return null;
  if (typeof raw === 'string') {
    try { return JSON.parse(raw); } catch { return null; }
  }
  return raw;
}

async function waitForJob(jobId) {
  while (true) {
    const detail = await api(`/generation-jobs/${jobId}`);
    if (detail.status === 'completed') return detail;
    if (detail.status === 'failed') throw new Error(detail.error?.message || '任务失败，请稍后重试');
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
}

async function completeVolumeCast(volume) {
  if (state.busy) return;
  try {
    setBusy('正在按简报补全势力…');
    const factions = await post(`/writing/volumes/${volume.id}/cast/factions/tasks`,
      {...(state.modelChoice ? {model: state.modelChoice} : {})});
    recordJob(factions);
    const factionJob = await waitForJob(factions.id);
    setBusy('正在按简报生成角色…');
    const characters = await post(`/writing/volumes/${volume.id}/cast/characters/tasks`,
      {...(state.modelChoice ? {model: state.modelChoice} : {})});
    recordJob(characters);
    const job = await waitForJob(characters.id);
    const created = factionJob.result?.created?.length || 0;
    const count = job.result?.must_cast?.length || 0;
    notify(created || count ? `已按简报补全 ${created} 个势力、${count} 位角色。` : '本卷没有需要补全的势力或角色。');
    await loadVolume(volume.id);
  } catch (error) {
    notify(`按简报补全失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

function plotBeatDisplay(volume, beat) {
  return element('li', {},
    element('strong', {}, `${volume.title || `第${volume.volume_number}卷`}-${beat.title}（${beat.phase || '过渡'}）`),
    element('div', {class: 'hero-meta'},
      beat.phase ? pill(beat.phase) : null,
      beat.target_words ? pill(`${Number(beat.target_words).toLocaleString()} 字`) : null),
    prose(beat.summary),
    beat.foreshadowing ? prose(`伏笔：${beat.foreshadowing}`) : null,
    beat.next_volume_foreshadow ? prose(`下一卷伏笔：${beat.next_volume_foreshadow}`) : null,
    actions(element('button', {type: 'button', class: 'button danger', click: event => {
      event.stopPropagation();
      void deletePlotBeat(beat, volume);
    }}, '删除节点')));
}

function plotBeatList(volume) {
  if (state.volumeError) return stack(muted(state.volumeError), button('重试节点', () => loadVolume(volume.id)));
  if (state.beats === null) return muted('正在读取剧情节点…');
  if (!state.beats.length) return muted('这一卷暂无剧情节点。');
  return element('ol', {class: 'numbered'}, ...state.beats.map(beat => plotBeatDisplay(volume, beat)));
}

function plotBeatDialog(volume) {
  const used = (state.beats || []).reduce((sum, beat) => sum + Number(beat.target_words || 0), 0);
  const budget = Number(volume.target_word_max || volume.target_word_min || 0);
  openAction({
    title: `新增剧情节点 · ${volume.title || `第${volume.volume_number}卷`}`,
    description: `节点会按“卷名-节点名（阶段）”展示。当前节点预算 ${used.toLocaleString()} / ${budget ? budget.toLocaleString() : '未设置'} 字；总预算不应超过本卷目标的 110%。`,
    submit: '保存节点',
    fields: [
      {name: 'title', label: '节点名称', required: true, maxlength: 200, placeholder: '例如：退婚起始'},
      {name: 'phase', label: '阶段', type: 'select', value: '过渡',
        choices: ['起始', '过渡', '高潮', '结尾'].map(item => ({value: item, label: item}))},
      {name: 'target_words', label: '预估字数', type: 'number', value: Math.max(1000, Math.round(budget / 8) || 10000), min: 0, max: 10000000},
      {name: 'summary', label: '节点内容', required: true, type: 'textarea', rows: 3, maxlength: 2000},
      {name: 'foreshadowing', label: '本节点伏笔', type: 'textarea', rows: 2, maxlength: 1000},
      {name: 'next_volume_foreshadow', label: '为下一卷埋的伏笔', type: 'textarea', rows: 2, maxlength: 1000},
    ],
    send: async data => {
      const target = Number(data.target_words) || 0;
      if (budget && used + target > budget * 1.1) {
        throw new Error(`节点预算超出本卷目标 110%（当前 ${used}，新增 ${target}，上限 ${Math.round(budget * 1.1)}）`);
      }
      await post('/plot-beats', {
        volume_id: volume.id,
        sort_order: Math.max(0, ...(state.beats || []).map(item => Number(item.sort_order) || 0)) + 1,
        title: data.title,
        summary: data.summary,
        phase: data.phase,
        target_words: target,
        foreshadowing: data.foreshadowing || '',
        next_volume_foreshadow: data.next_volume_foreshadow || '',
        beat_type: 'plot',
      });
      await loadVolume(volume.id);
    },
    success: () => '剧情节点已保存。',
  });
}

async function deletePlotBeat(beat, volume) {
  if (!window.confirm(`确定删除剧情节点「${beat.title}」吗？`)) return;
  try {
    await api(`/plot-beats/${beat.id}`, {method: 'DELETE'});
    notify('剧情节点已删除。');
    await loadVolume(volume.id);
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  }
}

function outlineVolumePane() {
  const volume = state.volume;
  if (!volume) return empty('选择一卷', '在左侧点选分卷，右侧显示本卷摘要、剧情节点与角色戏份。');
  const beatTotal = (state.beats || []).reduce((sum, beat) => sum + Number(beat.target_words || 0), 0);
  const beatBudget = Number(volume.target_word_max || volume.target_word_min || 0);
  const beats = plotBeatList(volume);
  const cast = state.volumeCast?.length ? stack(rule(), element('h3', {}, '本卷角色阶段档案'),
    ...state.volumeCast.map(row => stack(element('strong', {}, row.name), prose(row.scenes)))) : null;
  const chapters = state.volumeChapters;
  const planButton = chapters && !chapters.some(row => (row.content || '').trim())
    ? mutationButton('规划章节', () => planDialog(volume), 'primary', state.busy || state.worlds.length !== 1) : null;
  // 本卷已有规划章节时，可以只补缺号，不重新规划已有章节。
  const fillButton = chapters?.length && !chapters.some(row => (row.content || '').trim())
    ? mutationButton('补齐未规划章节', () => fillGapsDialog(volume), 'secondary',
      state.busy || state.worlds.length !== 1) : null;
  const wordRange = volume.target_word_min || volume.target_word_max
    ? `${volume.target_word_min || '未设'} — ${volume.target_word_max || '未设'} 字` : '';
  // 章节规划区间＝该卷已生成章节的章号范围；旧数据同样适用，无需回填。
  const planNumbers = (state.volumeChapters || []).map(row => Number(row.chapter_number))
    .filter(Number.isFinite).sort((left, right) => left - right);
  // 优先用分卷记录的计划区间（含末尾没规划成功的章号），旧数据回退到已有章节范围。
  const planStart = Number(volume.planned_chapter_start) || (planNumbers[0] ?? 0);
  const planEnd = Number(volume.planned_chapter_end) || (planNumbers[planNumbers.length - 1] ?? 0);
  const planPill = planEnd
    ? pill(planNumbers.length === planEnd - planStart + 1
      ? `章节规划：第 ${planStart}–${planEnd} 章`
      : `章节规划：第 ${planStart}–${planEnd} 章（已有 ${planNumbers.length} 章）`)
    : pill('尚未规划章节', true);
  const brief = planBriefOf(volume);
  const planningDetails = [
    ...(volume.plot_progression ? [['剧情进展规划', volume.plot_progression]] : []),
    ...(brief?.must_events?.length ? [['必含事件', brief.must_events.join('；')]] : []),
    ...((brief?.foreshadow_intent?.consume || []).length
      ? [['计划回收伏笔', `已选择 ${(brief.foreshadow_intent.consume || []).length} 条（标题见面板）`]] : []),
    ...((brief?.foreshadow_intent?.plant || []).length
      ? [['计划新埋伏笔', brief.foreshadow_intent.plant.map(item => item.title).join('、')]] : []),
    ...(brief?.brief_check ? [['简报对照', briefCheckText(brief.brief_check)]] : []),
  ];
  const hasCastPlan = Boolean(brief && !(brief.must_cast || []).length && ((brief.cast_requirements || []).length ||
    (brief.faction_requirements || []).some(item => item?.mode === 'new')));
  return element('section', {class: 'panel chapter-main'},
    element('header', {class: 'chapter-main-head'},
      element('h2', {class: 'chapter-main-title'}, `第 ${volume.volume_number} 卷 · ${volume.title || '未命名分卷'}`),
      element('div', {class: 'hero-meta'},
        wordRange ? pill(wordRange) : null,
        planPill,
        pill(`剧情节点 ${state.beats?.length ?? 0}`),
        beatBudget ? pill(`剧情预算 ${beatTotal.toLocaleString()} / ${beatBudget.toLocaleString()} 字`) : null,
        state.volumeCast?.length ? pill(`角色 ${state.volumeCast.length}`) : null),
      actions(
        hasCastPlan ? mutationButton('按简报补全角色与势力', () => completeVolumeCast(volume), 'secondary',
          state.busy || readOnlyProject()) : null,
        mutationButton('＋ 新增剧情节点', () => plotBeatDialog(volume), 'secondary', state.busy || readOnlyProject()),
        mutationButton('生成本卷配角', () => supportingCharacterDialog(volume), 'secondary',
          state.busy || state.worlds.length !== 1),
        mutationButton('生成已有角色阶段档案', () => characterProfileDialog(volume), 'secondary',
          state.busy || state.worlds.length !== 1),
        planButton,
        fillButton)),
    element('div', {class: 'chapter-main-body'}, stack(
      details(['分卷摘要', volume.summary], ['主角目标', volume.protagonist_goal], ['主要冲突', volume.main_conflict],
        ['高潮', volume.climax], ['结尾悬念', volume.ending_hook], ...planningDetails),
      rule(), element('h3', {}, '剧情节点'), beats,
      cast,
      state.outline ? stack(rule(), element('h3', {}, '大纲总览'),
        details(['主题', state.outline.themes], ['核心冲突', state.outline.central_conflict],
          ['大纲摘要', state.outline.summary])) : null)));
}

async function openOutlineMetrics() {
  if (!state.project) return;
  try {
    const data = await api(`/writing/projects/${state.project.id}/outline-plan/metrics`);
    const metrics = data.metrics || {};
    if (!metrics.supported) {
      notify('当前数据库还没有规划简报字段，请先执行 deployment/outline-plan-brief.sql。', 'error');
      return;
    }
    const percent = value => value == null ? '—' : `${Math.round(value * 100)}%`;
    overviewParameterDialog('规划质量', stack(
      element('div', {class: 'hero-meta'},
        pill(`规划过的卷 ${metrics.volumes_with_brief}`),
        pill(`已对照 ${metrics.checked}`),
        metrics.check_fail ? pill(`未命中 ${metrics.check_fail}`, true) : pill('全部命中')),
      prose(`阶段覆盖：${metrics.stage_covered}/${metrics.stage_expected}（${percent(metrics.stage_coverage)}）`),
      prose(`必含事件缺失：${metrics.missing_events} 条`),
      prose(`角色接入：${metrics.cast_attached}/${metrics.cast_expected}`),
      prose(`重写率：${metrics.rewritten_volumes}/${metrics.distinct_volumes}（${percent(metrics.rewrite_rate)}）`),
      muted('重写率按同一卷号出现在多个大纲版本里计算，是"事后补救"的近似指标；只统计带简报的分卷。')));
  } catch (error) {
    notify(`规划质量读取失败：${error.message}`, 'error');
  }
}

async function openWorkshop() {
  if (!state.project) return;
  if (state.creationWorkProjectId !== state.project.id) {
    state.creationWorkProjectId = state.project.id;
    state.creationWorkPanel = 'seed';
    state.creationWorkTemplateTab = 'world';
    state.creationWorkTemplatePage = 1;
    state.creationWorkEntityPage = {faction: 1, character: 1};
  }
  state.screen = 'project';
  state.tab = 'workshop';
  state.creationPlan = null;
  state.creationPlanError = null;
  state.creationPlanLoading = true;
  render();
  try {
    let plan = await api(`/creation-plans/projects/${state.project.id}`);
    let entities = await api(`/creation-plans/${plan.id}/entities`).catch(() => ({items: []}));
    const constructs = plan.stage_constructs || {};
    const needsStageConstructsAdoption = Boolean(constructs.plot_skeleton)
      && (!plan.world_seed
        || (!(entities.items || []).length
          && ((constructs.factions || []).length || (constructs.characters || []).length)));
    if (needsStageConstructsAdoption) {
      const adopted = await api(`/creation-plans/${plan.id}/adopt-stage-constructs`, {
        method: 'POST', data: {},
      });
      plan = adopted.plan || await api(`/creation-plans/projects/${state.project.id}`);
      entities = await api(`/creation-plans/${plan.id}/entities`).catch(() => ({items: []}));
    }
    const [worldTemplates, characterTemplates, plotTemplates] = await Promise.all([
      api('/world-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
      api('/character-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
      api('/plot-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
    ]);
    state.workshopWorldTemplates = worldTemplates;
    state.workshopCharacterTemplates = characterTemplates;
    state.workshopPlotTemplates = plotTemplates;
    const refs = plan.template_refs || {};
    state.workshopWorldSelection = new Set((refs.world_ids || []).map(String));
    state.workshopCharacterSelection = new Set((refs.character_ids || []).map(String));
    state.workshopPlotSelection = new Set((refs.plot_ids || []).map(String));
    state.creationPlan = plan;
    const outlines = await api('/outlines', {filters: {project_id: state.project.id}})
      .then(page => (page.items || []).filter(item => String(item.project_id) === String(state.project.id)))
      .catch(() => []);
    state.creationMode = outlines.length ? 'continuation' : 'seed';
    state.creationContinuation = null;
    state.creationContinuationOptions = [];
    state.creationContinuationSelected = -1;
    const draft = plan.seed_draft || {};
    const seed = draft.seed || plan.world_seed || {};
    const worldConstruct = constructs.world || {};
    const stageRules = Array.isArray(worldConstruct.key_points)
      ? worldConstruct.key_points.filter(point => typeof point === 'string' && point.trim()).slice(0, 6)
      : [];
    state.creationSeedDraft = {
      core_concept: seed.core_concept || state.project?.premise
        || (typeof worldConstruct.summary === 'string' ? worldConstruct.summary.slice(0, 400) : ''),
      era: seed.era || (constructs.world ? '' : (state.project?.setting === '待在世界观向导中确认'
        ? '' : state.project?.setting)) || '',
      tone: seed.tone || state.project?.tone || '',
      rules: Array.isArray(seed.rules) ? [...seed.rules] : stageRules,
      power_system: seed.power_system || '',
      constraints: Array.isArray(seed.constraints) ? [...seed.constraints] : [],
      taboo: seed.taboo || '',
      hook: seed.hook || '',
      summary: seed.summary
        || (typeof worldConstruct.summary === 'string' ? worldConstruct.summary.slice(0, 1000) : ''),
    };
    state.creationSeedStep = Math.max(0, Math.min(Number(draft.step) || 0, creationSeedSteps.length - 1));
    state.creationSeedOptions = [];
    state.creationSeedCandidates = [];
    state.creationSeedCandidateLoading = false;
    state.creationSeedDirection = draft.direction || '';
    state.creationSeedOptionLoading = false;
    state.creationSeedEditing = !plan.world_seed;
    state.creationSeedSaving = false;
    state.creationFactions = (entities.items || []).filter(item => item.kind === 'faction');
    state.creationCharacters = (entities.items || []).filter(item => item.kind === 'character');
  } catch (error) {
    state.creationPlanError = error.message;
  } finally {
    state.creationPlanLoading = false;
    render();
  }
}

const creationSeedSteps = [
  {key: 'core_concept', label: '核心概念', hint: '先定这本书最独特的一句话设定。', min: 2,
    presets: ['一座靠灵脉运转的旧城，所有力量都要用记忆交换',
      '被宗门放逐的少年，靠一本残缺账簿重建自己的势力',
      '大陆最后一位守夜人，必须在王朝崩塌前找到继承者']},
  {key: 'era', label: '时代与地理', hint: '故事发生在什么时代、什么地理范围。', min: 2,
    presets: ['古代·山海之间的修仙王朝末年', '近未来·灵气复苏后的旧城',
      '架空大陆·旧秩序刚崩塌的十年']},
  {key: 'tone', label: '故事基调', hint: '读者读这本书时应该有的情绪。', min: 1,
    presets: ['冷峻克制，带一点黑色幽默', '热血爽快，成长与反击',
      '温柔治愈，日常与羁绊', '悬疑压抑，信息差与代价']},
  {key: 'rules', label: '硬规则', hint: '写 3—6 条会真正约束人物选择的规则，每行一条。', min: 3, multi: true,
    presets: [['灵脉会回应人的执念', '每次借力都要偿还一段记忆', '灵脉一旦被唤醒就无法沉睡'],
      ['修行必须留下可见的代价', '境界越高，越难隐藏自己的欲望', '同一块灵脉不能同时被两人继承'],
      ['超凡力量不能直接改变生死', '所有誓言都会在灵石中留下回声', '越接近真相，越容易被旧城记住']]},
  {key: 'power_system', label: '力量体系、代价与限制', hint: '力量从哪里来，代价是什么，为什么不能滥用。', min: 2,
    presets: ['以记忆为燃料借用灵脉，短期改写现实', '以寿命换取预知，知道得越多越难改变',
      '没有超凡力量，只有资源、信息差与人心']},
  {key: 'constraints', label: '世界禁区 / 稀缺条件', hint: '写 1—5 条世界层面的限制，每行一条。', min: 1, multi: true,
    presets: [['旧城之外的人无法感知灵脉', '灵脉核心不能被两人同时触碰', '每次借力都会留下痕迹'],
      ['高阶力量不能在凡人聚集地使用', '所有复生都要用另一个人的记忆交换'],
      ['灵脉井每天只能开启一次', '离开旧城的人会逐渐忘记自己的名字']]},
  {key: 'taboo', label: '最不能触碰的禁忌', hint: '这个世界里，碰了就会付出巨大代价的事。', min: 2,
    presets: ['不能对灵脉说出真名', '不能复活已经死去的人', '不能同时许下两个愿望']},
  {key: 'hook', label: '开篇钩子', hint: '第一章就能抓住读者的具体异常或悬念。', min: 2,
    presets: ['主角在拆迁现场听见地下传来自己的心跳', '一封来自十年后的信，落款是主角自己',
      '所有人都在等一个已经死了的人']},
  {key: 'summary', label: '一句话总览', hint: '用一两句话概括世界、主角和核心冲突。', min: 10,
    presets: ['一座靠灵脉运转的旧城，所有力量都要用记忆交换，主角必须在忘记自己之前查清灵脉的来历。',
      '被放逐的少年带着一本残缺账簿回到宗门，用账目和人心重写修行界的规则。',
      '王朝崩塌前夜，最后一位守夜人必须在旧神与新城之间选一个继承者。']},
];

function creationSeedStep() {
  return creationSeedSteps[Math.max(0, Math.min(state.creationSeedStep, creationSeedSteps.length - 1))];
}

function creationSeedText(step) {
  const value = state.creationSeedDraft?.[step.key];
  return Array.isArray(value) ? value.join('\n') : (value || '');
}

function setCreationSeedValue(step, text) {
  const value = step.multi
    ? String(text || '').split('\n').map(row => row.trim()).filter(Boolean)
    : String(text || '').trim();
  state.creationSeedDraft = {...(state.creationSeedDraft || {}), [step.key]: value};
  state.creationSeedOptions = [];
}

function creationSeedStepError(step) {
  const value = state.creationSeedDraft?.[step.key];
  if (step.multi) {
    if ((value || []).length < step.min) return `至少填写 ${step.min} 条`;
  } else if (String(value || '').trim().length < step.min) {
    return `至少填写 ${step.min} 个字`;
  }
  return '';
}

function seedOptionLabel(step, option) {
  return step.multi ? option.replace(/\n/g, '；') : option;
}

function seedDraftPayload() {
  return {seed: state.creationSeedDraft || {}, step: state.creationSeedStep,
    direction: state.creationSeedDirection.trim()};
}

async function persistSeedDraft(showNotice = false) {
  const plan = state.creationPlan;
  if (!plan || state.creationSeedSaving) return;
  state.creationSeedSaving = true;
  try {
    const updated = await api(`/creation-plans/${plan.id}/world-seed/draft`, {
      method: 'PUT', data: seedDraftPayload(),
    });
    state.creationPlan = {...plan, seed_draft: updated.seed_draft};
    if (showNotice) notify('世界观草稿已保存。');
  } catch (error) {
    if (showNotice) notify(`保存失败：${error.message}`, 'error');
  } finally {
    state.creationSeedSaving = false;
  }
}

function scheduleSeedDraftSave() {
  if (state.creationSeedSaveTimer) clearTimeout(state.creationSeedSaveTimer);
  state.creationSeedSaveTimer = setTimeout(() => {
    state.creationSeedSaveTimer = null;
    void persistSeedDraft();
  }, 700);
}

async function generateSeedOptions() {
  const plan = state.creationPlan;
  const step = creationSeedStep();
  if (!plan || state.creationSeedOptionLoading) return;
  state.creationSeedOptionLoading = true;
  render();
  try {
    const data = await api(`/creation-plans/${plan.id}/world-seed/options`, {
      method: 'POST',
      data: {field: step.key, seed: state.creationSeedDraft || {}, count: 4,
        instruction: state.creationSeedDirection.trim()},
    });
    state.creationSeedOptions = data.options || [];
  } catch (error) {
    notify(`选项生成失败：${error.message}`, 'error');
  } finally {
    state.creationSeedOptionLoading = false;
    render();
  }
}

async function saveWorkshopSeed() {
  const plan = state.creationPlan;
  if (!plan) return;
  for (const step of creationSeedSteps) {
    const error = creationSeedStepError(step);
    if (error) {
      state.creationSeedStep = creationSeedSteps.indexOf(step);
      notify(`${step.label}：${error}`, 'error');
      render();
      return;
    }
  }
  setBusy('正在保存世界观种子…');
  try {
    state.creationPlan = await api(`/creation-plans/${plan.id}/world-seed`, {
      method: 'PUT', data: state.creationSeedDraft || {},
    });
    state.creationSeedEditing = false;
    notify('世界观种子已保存，可以继续生成势力与角色。');
  } catch (error) {
    notify(`保存失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

async function nextCreationSeedStep() {
  const step = creationSeedStep();
  const error = creationSeedStepError(step);
  if (error) {
    notify(`${step.label}：${error}`, 'error');
    return;
  }
  await persistSeedDraft();
  if (state.creationSeedStep >= creationSeedSteps.length - 1) {
    await saveWorkshopSeed();
    return;
  }
  state.creationSeedStep += 1;
  state.creationSeedOptions = [];
  state.creationSeedDirection = '';
  render();
}

async function previousCreationSeedStep() {
  if (state.creationSeedStep <= 0) return;
  await persistSeedDraft();
  state.creationSeedStep -= 1;
  state.creationSeedOptions = [];
  state.creationSeedDirection = '';
  render();
}

function applySeedOption(step, value) {
  setCreationSeedValue(step, value);
  void nextCreationSeedStep();
}

function creationSeedSummaryPanel() {
  const seed = state.creationPlan?.world_seed;
  if (!seed) return null;
  return panel('世界观种子', stack(
    muted('已保存。需要调整时点「修改种子」；完整内容可点「查看全文」。'),
    muted(`核心：${creationShortText(seed.core_concept, 60)}`),
    muted(`时代：${creationShortText(seed.era, 80)} · 基调：${creationShortText(seed.tone, 60)}`),
    muted(`硬规则：${creationShortText((seed.rules || []).join('；'), 100) || '未填写'}`),
    muted(`力量体系：${creationShortText(seed.power_system, 90) || '未填写'}`),
    muted(`开篇钩子：${creationShortText(seed.hook, 90) || '未填写'}`),
    actions(
      button('查看全文', () => openCreationSeedDetail(seed), 'secondary'),
      button('修改种子', () => {
        state.creationSeedEditing = true;
        state.creationSeedStep = 0;
        state.creationSeedOptions = [];
        render();
      }, 'secondary'))));
}

function creationShortText(value, limit = 100) {
  const text = String(value || '').replace(/\s+/g, ' ').trim();
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
}

function openCreationSeedDetail(seed) {
  overviewParameterDialog('世界观种子', stack(
    prose(`核心概念：${seed.core_concept || '未填写'}`),
    muted(`时代与地理：${seed.era || '未填写'}`),
    muted(`故事基调：${seed.tone || '未填写'}`),
    ...(seed.rules || []).map((rule, index) => muted(`硬规则 ${index + 1}：${rule}`)),
    prose(`力量体系：${seed.power_system || '未填写'}`),
    (seed.constraints || []).length
      ? prose(`约束：${(seed.constraints || []).join('；')}`) : null,
    seed.taboo ? prose(`禁忌：${seed.taboo}`) : null,
    prose(`开篇钩子：${seed.hook || '未填写'}`),
    prose(`总结：${seed.summary || '未填写'}`)));
}

async function generateCreationSeedCandidates() {
  const plan = state.creationPlan;
  if (!plan || state.creationSeedCandidateLoading) return;
  state.creationSeedCandidateLoading = true;
  render();
  try {
    const data = await api(`/creation-plans/${plan.id}/world-seed/candidates`, {
      method: 'POST', data: {instruction: state.creationSeedDirection.trim()},
    });
    state.creationSeedCandidates = data.candidates || [];
    notify(`生成了 ${state.creationSeedCandidates.length} 个世界观候选。`);
  } catch (error) {
    notify(`候选生成失败：${error.message}`, 'error');
  } finally {
    state.creationSeedCandidateLoading = false;
    render();
  }
}

function applyCreationSeedCandidate(candidate) {
  state.creationSeedDraft = {...(state.creationSeedDraft || {}), ...candidate};
  state.creationSeedStep = creationSeedSteps.length - 1;
  state.creationSeedOptions = [];
  state.creationSeedCandidates = [];
  render();
}

function creationSeedPanel() {
  const step = creationSeedStep();
  const index = creationSeedSteps.indexOf(step);
  const total = creationSeedSteps.length;
  const text = creationSeedText(step);
  const textarea = element('textarea', {id: 'seed-step-value', rows: step.multi ? 5 : 3,
    placeholder: step.multi ? '每行一条' : '也可以直接写自己的版本'}, text);
  textarea.addEventListener('input', () => {
    setCreationSeedValue(step, textarea.value);
    scheduleSeedDraftSave();
  });
  const presets = (step.presets || []).map(preset => {
    const value = Array.isArray(preset) ? preset.join('\n') : preset;
    return button(seedOptionLabel(step, value), () => applySeedOption(step, value), 'secondary');
  });
  const generated = state.creationSeedOptions.map(option => button(seedOptionLabel(step, option), () => applySeedOption(step, option), 'secondary'));
  const direction = element('input', {id: 'seed-step-direction', type: 'text', maxlength: 500,
    placeholder: '可选：告诉 AI 你想要的方向，例如「更冷峻，代价更重」'});
  direction.value = state.creationSeedDirection;
  direction.addEventListener('input', () => {
    state.creationSeedDirection = direction.value;
    scheduleSeedDraftSave();
  });
  const progress = element('div', {class: 'seed-progress'}, ...creationSeedSteps.map((item, dot) =>
    element('span', {class: 'seed-progress-dot', 'aria-current': dot === index ? 'step' : null})));
  const body = element('div', {class: 'seed-card-body'}, stack(
    element('p', {class: 'eyebrow'}, `第 ${index + 1} / ${total} 张卡片`),
    element('h2', {class: 'seed-card-title'}, step.label),
    muted(step.hint),
    muted('选一个预设，或直接填写自己的版本；完成后自动进入下一张卡片。'),
    element('div', {class: 'seed-presets'}, ...presets),
    textarea,
    element('div', {class: 'seed-direction'}, direction,
      button(state.creationSeedOptionLoading ? '正在生成…' : 'AI 生成 3—4 个选项',
        () => void generateSeedOptions(), 'secondary', state.creationSeedOptionLoading)),
    generated.length ? stack(muted('AI 根据你的方向生成：'), element('div', {class: 'seed-presets seed-generated'}, ...generated)) : null,
    state.creationSeedCandidates.length ? stack(
      muted('模板融合候选（整份种子，点击应用）：'),
      element('div', {class: 'seed-candidates'}, ...state.creationSeedCandidates.map((candidate, candidateIndex) =>
        element('button', {type: 'button', class: 'seed-candidate', click: () => applyCreationSeedCandidate(candidate)},
          element('strong', {}, `候选 ${candidateIndex + 1} · ${candidate.core_concept}`),
          element('p', {}, candidate.summary),
          element('div', {class: 'hero-meta'}, pill(candidate.era), pill(candidate.tone)))))) : null));
  return element('section', {class: 'seed-card'}, stack(
    element('header', {class: 'seed-card-head'}, progress,
      actions(button('保存草稿', () => void persistSeedDraft(true), 'secondary', state.creationSeedSaving))),
    body,
    element('footer', {class: 'seed-card-foot'},
      muted(`第 ${index + 1} / ${total} 张`),
      actions(button(state.creationSeedCandidateLoading ? '正在生成候选…' : '融合模板生成 3 个候选',
        () => void generateCreationSeedCandidates(), 'secondary', state.creationSeedCandidateLoading || state.busy),
      button('上一张', () => void previousCreationSeedStep(), 'secondary', index === 0 || state.busy),
        button(index === total - 1 ? '保存并完成' : '完成并进入下一张', () => void nextCreationSeedStep(), 'primary', state.busy)))));
}

function creationEntityFields(entity) {
  const draft = entity.draft || {};
  const base = [
    {name: 'motivation', label: '核心动机', type: 'textarea', rows: 2, value: draft.motivation || ''},
    {name: 'conflict', label: '核心冲突', type: 'textarea', rows: 2, value: draft.conflict || ''},
  ];
  if (entity.kind === 'faction') {
    return [
      {name: 'alignment', label: '势力立场', type: 'select', value: draft.alignment || '',
        choices: factionChoiceOptions(factionAlignments)},
      {name: 'behavior', label: '行事方式（可选）', type: 'select', value: draft.behavior || '',
        choices: factionChoiceOptions(factionBehaviors)},
      {name: 'goal', label: '当前目标', type: 'textarea', rows: 2, value: draft.goal || ''},
      {name: 'structure', label: '组织架构（树形文本，├─/└─ 缩进）', type: 'textarea', rows: 8,
        maxlength: 3000, value: draft.structure || ''},
      {name: 'history', label: '部分历史（按时间顺序）', type: 'textarea', rows: 4, value: draft.history || ''},
      {name: 'resources', label: '资源', type: 'textarea', rows: 2, value: draft.resources || ''},
      {name: 'internal_conflicts', label: '内部矛盾', type: 'textarea', rows: 2, value: draft.internal_conflicts || ''},
      {name: 'current_pressure', label: '当前压力', type: 'textarea', rows: 2, value: draft.current_pressure || ''},
      {name: 'hooks', label: '剧情钩子（每行一条）', type: 'textarea', rows: 3, value: (draft.hooks || []).join('\n')},
    ];
  }
  return [
    {name: 'role', label: '剧情职能', type: 'text', value: draft.role || ''},
    {name: 'gender', label: '性别', type: 'text', value: draft.gender || ''},
    {name: 'age', label: '年龄', type: 'text', value: draft.age || ''},
    {name: 'faction', label: '所属势力', type: 'text', value: draft.faction || ''},
    ...base,
    {name: 'arc', label: '成长弧线', type: 'textarea', rows: 2, value: draft.arc || ''},
    {name: 'secret', label: '秘密', type: 'textarea', rows: 2, value: draft.secret || ''},
    {name: 'appearance', label: '外貌', type: 'textarea', rows: 2, value: draft.appearance || ''},
    {name: 'speech_style', label: '说话方式', type: 'textarea', rows: 2, value: draft.speech_style || ''},
    {name: 'autobiography', label: '角色自传（会进剧情的部分）', type: 'textarea', rows: 10, value: draft.autobiography || ''},
    {name: 'hooks', label: '剧情钩子（每行一条）', type: 'textarea', rows: 3, value: (draft.hooks || []).join('\n')},
  ];
}

function editCreationEntity(entity) {
  const plan = state.creationPlan;
  openAction({
    title: `编辑${entity.kind === 'faction' ? '势力' : '角色'} · ${entity.name}`,
    description: '保存后会生成新版本；已定稿实体需要先解锁。关系列表暂不在此编辑，会原样保留。',
    submit: '保存草稿',
    fields: creationEntityFields(entity),
    send: async data => {
      const hooksText = data.hooks;
      delete data.hooks;
      const draft = {...entity.draft, ...data,
        hooks: String(hooksText || '').split('\n').map(row => row.trim()).filter(Boolean)};
      return api(`/creation-plans/${plan.id}/entities/${entity.id}`,
        {method: 'PUT', data: {draft}});
    },
    success: () => `已保存${entity.name}的新版本。`,
    after: async receipt => { replaceCreationEntityLocal(receipt); },
  });
}

function rewriteCreationEntity(entity) {
  const plan = state.creationPlan;
  openAction({
    title: `重写 · ${entity.name}`,
    description: '只重写这一份草稿，保持姓名不变；可要求调整目标、历史、动机或自传。',
    fields: [{...noteField, label: '重写要求', required: true,
      placeholder: '例如：让这个势力更被动，目标改为保住旧城'}],
    useModel: true,
    taskPath: `/creation-plans/${plan.id}/entities/${entity.id}/rewrite/tasks`,
  });
}

async function deleteCreationEntity(entity) {
  if (!globalThis.confirm(`删除草稿「${entity.name}」？`)) return;
  try {
    await api(`/creation-plans/${state.creationPlan.id}/entities/${entity.id}`, {method: 'DELETE'});
    const list = entity.kind === 'faction' ? state.creationFactions : state.creationCharacters;
    const index = list.findIndex(item => String(item.id) === String(entity.id));
    if (index >= 0) list.splice(index, 1);
    notify(`已删除${entity.name}。`);
    render();
  } catch (error) {
    notify(`删除失败：${error.message}`, 'error');
  }
}

async function generateCharacterCandidates() {
  const plan = state.creationPlan;
  if (!plan) return;
  setBusy('正在生成角色候选…');
  try {
    const data = await post(`/creation-plans/${plan.id}/characters/candidates`, {
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    showCharacterCandidates(data.candidates || []);
  } catch (error) {
    notify(`角色候选生成失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function showCharacterCandidates(candidates) {
  if (!candidates.length) { notify('没有生成角色候选。', 'error'); return; }
  openAction({
    title: `角色候选（${candidates.length}）`,
    description: '勾选要入档的角色；已定稿角色不会被覆盖。入档后继续生成/校准角色自传与出场规划。',
    submit: '保存选中角色',
    fields: [],
    wide: true,
    extra: stack(...candidates.map((item, index) => element('label', {class: 'creation-card'},
      element('div', {class: 'hero-meta'},
        element('input', {type: 'checkbox', checked: true, 'data-character-candidate': String(index)}),
        element('strong', {}, item.name),
        item.role ? pill(item.role) : null,
        item.faction ? pill(item.faction) : null),
      item.motivation ? prose(`动机：${item.motivation}`) : null,
      item.conflict ? prose(`冲突：${item.conflict}`) : null,
      muted(`出场：第 ${item.debut_volume || 1} 卷 · 铺垫：${item.setup_volume ? `第 ${item.setup_volume} 卷` : '无'}`),
      item.appearance_plan ? muted(`出场计划：${item.appearance_plan}`) : null,
      item.autobiography ? muted(`自传：${item.autobiography.slice(0, 260)}…`) : null))),
    send: async () => {
      const selected = [];
      document.querySelectorAll('[data-character-candidate]:checked').forEach(input => {
        const item = candidates[Number(input.dataset.characterCandidate)];
        if (item) selected.push(item);
      });
      if (!selected.length) throw new Error('请至少选择一个角色');
      const result = await post(`/creation-plans/${state.creationPlan.id}/characters/commit`,
        {characters: selected});
      return {count: result.items?.length || selected.length};
    },
    success: receipt => `已保存 ${receipt.count} 个角色草稿。`,
    after: async () => refreshCreationWorkbenchEntities(),
  });
}

async function generateFactionCandidates() {
  const plan = state.creationPlan;
  if (!plan) return;
  setBusy('正在生成势力候选…');
  try {
    const data = await post(`/creation-plans/${plan.id}/factions/candidates`, {
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    showFactionCandidates(data.candidates || []);
  } catch (error) {
    notify(`势力候选生成失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function showFactionCandidates(candidates) {
  if (!candidates.length) { notify('没有生成势力候选。', 'error'); return; }
  openAction({
    title: `势力候选（${candidates.length}）`,
    description: '勾选要加入草稿的势力；已定稿势力不会被覆盖。后续仍可继续生成新候选。',
    submit: '保存选中势力',
    fields: [],
    extra: stack(...candidates.map((item, index) => element('label', {class: 'creation-card'},
      element('div', {class: 'hero-meta'},
        element('input', {type: 'checkbox', checked: true, 'data-faction-candidate': String(index)}),
        element('strong', {}, item.name),
        item.alignment ? pill(item.alignment) : null,
        item.behavior ? pill(item.behavior) : null,
        item.goal ? pill('有目标') : null),
      item.goal ? prose(`目标：${item.goal}`) : null,
      item.history ? prose(`历史：${item.history}`) : null,
      (item.hooks || []).length ? muted(`钩子：${item.hooks.join('；')}`) : null))),
    send: async () => {
      const selected = [];
      document.querySelectorAll('[data-faction-candidate]:checked').forEach(input => {
        const item = candidates[Number(input.dataset.factionCandidate)];
        if (item) selected.push(item);
      });
      if (!selected.length) throw new Error('请至少选择一个势力');
      const result = await post(`/creation-plans/${state.creationPlan.id}/factions/commit`,
        {factions: selected});
      return {count: result.items?.length || selected.length};
    },
    success: receipt => `已保存 ${receipt.count} 个势力草稿。`,
    after: async () => refreshCreationWorkbenchEntities(),
  });
}

function startCreationEntities(kind) {
  const plan = state.creationPlan;
  if (kind === 'character' && !state.creationFactions.length) {
    notify('请先生成或保存至少一个势力草稿。', 'error');
    return;
  }
  if (kind === 'faction') { void generateFactionCandidates(); return; }
  if (kind === 'character') { void generateCharacterCandidates(); return; }
  openAction({
    title: kind === 'faction' ? '生成势力草稿' : '生成角色自传',
    description: kind === 'faction'
      ? 'AI 会根据世界观种子设计 3—5 个互相牵制的势力，写目标、部分历史、资源、内部矛盾与剧情钩子。'
      : 'AI 会根据世界观种子和势力草稿生成 4—7 个核心角色，每人一份 800—1500 字自传。',
    fields: [noteField],
    useModel: true,
    taskPath: `/creation-plans/${plan.id}/${kind === 'faction' ? 'factions' : 'characters'}/tasks`,
  });
}

async function toggleCreationLock(entity) {
  try {
    const saved = await api(`/creation-plans/${state.creationPlan.id}/entities/${entity.id}/lock`,
      {method: 'POST', data: {locked: !entity.locked}});
    notify(entity.locked ? `已解锁${entity.name}。` : `已定稿${entity.name}；定稿后进入剧情分配。`);
    replaceCreationEntityLocal(saved);
  } catch (error) {
    notify(`操作失败：${error.message}`, 'error');
  }
}

async function openCreationVersions(entity) {
  try {
    const data = await api(`/creation-plans/${state.creationPlan.id}/entities/${entity.id}/versions`);
    const items = data.items || [];
    const body = stack(
      muted('回退会用历史草稿生成一个新版本，不会删除已有版本；已定稿实体需要先解锁。'),
      ...(items.length ? items.map(item => element('article', {class: 'creation-card'}, stack(
        element('div', {class: 'hero-meta'}, strong(`v${item.version}`), pill(item.source || 'manual')),
        prose((item.draft.autobiography || item.draft.history || item.draft.goal || '').slice(0, 220)),
        actions(button('回退到此版本', async () => {
          try {
            await api(`/creation-plans/${state.creationPlan.id}/entities/${entity.id}/versions/${item.version}/restore`,
              {method: 'POST'});
            document.querySelector('#action-dialog')?.close();
            notify(`已回退到 v${item.version}，并生成新版本。`);
            await refreshCreationWorkbenchEntities();
          } catch (error) {
            notify(`回退失败：${error.message}`, 'error');
          }
        }, 'secondary', entity.locked))))) : [muted('还没有版本记录。')]));
    overviewParameterDialog(`版本历史 · ${entity.name}`, body);
  } catch (error) {
    notify(`版本读取失败：${error.message}`, 'error');
  }
}

async function openCreationDiscussion(entity) {
  try {
    const data = await api(`/creation-plans/${state.creationPlan.id}/entities/${entity.id}/messages`);
    const items = data.items || [];
    const history = items.length ? stack(...items.map(item => element('div', {class: 'creation-card'},
      element('strong', {}, item.role === 'user' ? '你' : 'AI'),
      prose(item.content)))) : muted('还没有讨论记录；可以先问一个具体问题，或要求修改某个设定。');
    openAction({
      title: `讨论 · ${entity.name}`,
      description: '可以追问设定，也可以要求修改目标、历史、动机或自传；AI 若返回修改稿会自动保存为新版本，可在「历史」里回退。',
      submit: '发送讨论',
      fields: [{name: 'message', label: '你想讨论或修改什么', type: 'textarea', rows: 4,
        required: true, placeholder: '例如：这个势力的目标太被动，改成主动争夺灵脉井'}],
      extra: stack(history),
      useModel: true,
      taskPath: `/creation-plans/${state.creationPlan.id}/entities/${entity.id}/messages/tasks`,
    });
  } catch (error) {
    notify(`讨论记录读取失败：${error.message}`, 'error');
  }
}

async function finalizeAllCreationEntities(kind) {
  const plan = state.creationPlan;
  const items = kind === 'faction' ? state.creationFactions : state.creationCharacters;
  const pending = (items || []).filter(item => !item.locked);
  if (!plan || !pending.length || state.busy) return;
  setBusy('正在一键定稿…');
  render();
  let done = 0;
  const failed = [];
  try {
    for (const entity of pending) {
      try {
        const saved = await api(`/creation-plans/${plan.id}/entities/${entity.id}/lock`,
          {method: 'POST', data: {locked: true}});
        const list = kind === 'faction' ? state.creationFactions : state.creationCharacters;
        const index = list.findIndex(item => String(item.id) === String(entity.id));
        if (index >= 0 && saved) list[index] = saved;
        done += 1;
      } catch (error) {
        failed.push(`${entity.name}：${error.message}`);
      }
    }
  } finally {
    setBusy();
  }
  await refreshCreationWorkbenchEntities();
  if (failed.length) {
    notify(`已定稿 ${done} 个${kind === 'faction' ? '势力' : '角色'}，${failed.length} 个失败：`
      + failed.slice(0, 3).join('；'), 'error');
  } else {
    notify(`已一键定稿 ${done} 个${kind === 'faction' ? '势力' : '角色'}。`);
  }
}

function creationEntityPanel(kind) {
  const items = kind === 'faction' ? state.creationFactions : state.creationCharacters;
  const sortedItems = [...items].sort((left, right) => Number(Boolean(left.locked)) - Number(Boolean(right.locked)));
  const pendingCount = items.filter(item => !item.locked).length;
  const title = kind === 'faction' ? `势力草稿（${items.length}）` : `角色草稿（${items.length}）`;
  const canGenerate = Boolean(state.creationPlan.world_seed) &&
    (kind === 'faction' || state.creationFactions.length > 0);
  const pageSize = 4;
  const pageCount = Math.max(1, Math.ceil(sortedItems.length / pageSize));
  const page = Math.min(Math.max(1, Number(state.creationWorkEntityPage[kind]) || 1), pageCount);
  state.creationWorkEntityPage[kind] = page;
  const pageItems = sortedItems.slice((page - 1) * pageSize, page * pageSize);
  const canPage = pageCount > 1;
  const cards = pageItems.map(entity => {
    const draft = entity.draft || {};
    const summaryLines = kind === 'faction'
      ? [draft.goal ? `目标：${draft.goal}` : '', draft.resources ? `资源：${draft.resources}` : '']
      : [draft.role ? `定位：${draft.role}` : '',
        draft.motivation ? `动机：${draft.motivation}` : '',
        draft.arc ? `弧线：${draft.arc}` : ''];
    return element('article', {class: 'creation-card'}, stack(
      element('div', {class: 'hero-meta'}, element('strong', {}, entity.name),
        pill(`v${entity.version}`), entity.locked ? pill('已定稿', true) : null,
        draft.is_protagonist ? pill('主角', true) : null,
        draft.alignment ? pill(draft.alignment) : null,
        draft.behavior ? pill(draft.behavior) : null,
        draft.faction ? pill(draft.faction) : null),
      ...summaryLines.filter(Boolean).map(line => muted(creationShortText(line, 90))),
      actions(button('查看全文', () => openCreationEntityDetail(entity, kind), 'secondary'),
        button('讨论', () => openCreationDiscussion(entity), 'secondary', entity.locked),
        button(entity.locked ? '解锁' : '定稿', () => void toggleCreationLock(entity), 'secondary'),
        button('历史', () => void openCreationVersions(entity), 'secondary'),
        button('编辑', () => editCreationEntity(entity), 'secondary', entity.locked),
        button('重写', () => rewriteCreationEntity(entity), 'secondary', entity.locked),
        button('删除', () => void deleteCreationEntity(entity), 'secondary', entity.locked))));
  });
  return panel(title, stack(
    muted(kind === 'faction'
      ? '势力先有当前目标与部分历史，后续剧情分配才能让它们真正推动冲突。'
      : '角色自传只写会进剧情的出身、关键事件、第一次选择与代价；每次只生成一位主角，其余为配角/对手。生成前请先生成势力。'),
    actions(button(kind === 'faction' ? '生成势力' : '生成角色', () => startCreationEntities(kind),
      'primary', !canGenerate),
    button('一键定稿', () => void finalizeAllCreationEntities(kind), 'secondary',
      !pendingCount || state.busy)),
    ...(cards.length ? cards : [muted(kind === 'faction' ? '还没有势力草稿。' : '还没有角色草稿。')]),
    canPage ? element('div', {class: 'template-pager'},
      button('上一页', () => { state.creationWorkEntityPage[kind] = page - 1; render(); }, 'secondary', page <= 1),
      muted(`第 ${page} / ${pageCount} 页`),
      button('下一页', () => { state.creationWorkEntityPage[kind] = page + 1; render(); }, 'secondary', page >= pageCount)) : null));
}

function creationEntityDetailContent(entity, kind) {
  const draft = entity.draft || {};
  const section = (label, value) => value
    ? element('div', {}, element('h4', {}, label),
      label === '组织架构'
        ? element('pre', {class: 'faction-structure-tree'}, String(value))
        : prose(String(value)))
    : null;
  const relationText = (draft.relations || []).map(item =>
    `${item.target || ''}（${item.relation || ''}）：${item.summary || ''}`).join('；');
  const fields = kind === 'faction'
    ? [
        ['立场', draft.alignment], ['行事方式', draft.behavior], ['目标', draft.goal],
        ['组织架构', draft.structure],
        ['历史', draft.history], ['资源', draft.resources],
        ['内部冲突', draft.internal_conflicts], ['当前压力', draft.current_pressure],
        ['关系', relationText], ['钩子', (draft.hooks || []).join('；')],
      ]
    : [
        ['定位', draft.role], ['性别', draft.gender], ['年龄', draft.age],
        ['所属势力', draft.faction],
        ['出场 / 铺垫', `第 ${draft.debut_volume || 1} 卷 · ${draft.setup_volume ? `第 ${draft.setup_volume} 卷开始铺垫` : '不提前铺垫'}`],
        ['动机', draft.motivation], ['冲突', draft.conflict], ['弧线', draft.arc],
        ['秘密', draft.secret], ['外貌', draft.appearance],
        ['语言风格', draft.speech_style], ['出场计划', draft.appearance_plan],
        ['铺垫计划', draft.foreshadow_plan], ['自传', draft.autobiography],
        ['关系', relationText], ['钩子', (draft.hooks || []).join('；')],
      ];
  return stack(
    element('div', {class: 'hero-meta'}, element('strong', {}, entity.name),
      pill(`v${entity.version}`), entity.locked ? pill('已定稿', true) : null),
    ...fields.map(([label, value]) => section(label, value)));
}

function openCreationEntityDetail(entity, kind) {
  overviewParameterDialog(
    `${kind === 'faction' ? '势力' : '角色'}详情：${entity.name}`,
    creationEntityDetailContent(entity, kind));
}

function replaceCreationEntityLocal(entity) {
  if (!entity) return;
  const list = entity.kind === 'faction' ? state.creationFactions : state.creationCharacters;
  const index = list.findIndex(item => String(item.id) === String(entity.id));
  if (index >= 0) list[index] = entity;
  else list.push(entity);
  render();
}

async function refreshCreationWorkbenchEntities() {
  try {
    const plan = await api(`/creation-plans/projects/${state.project.id}`);
    const entities = await api(`/creation-plans/${plan.id}/entities`).catch(() => ({items: []}));
    state.creationPlan = plan;
    state.creationFactions = (entities.items || []).filter(item => item.kind === 'faction');
    state.creationCharacters = (entities.items || []).filter(item => item.kind === 'character');
    render();
  } catch (error) {
    notify(`刷新工作台数据失败：${error.message}`, 'error');
  }
}

function startCreationAllocation() {
  const plan = state.creationPlan;
  if (!state.creationFactions.some(item => item.locked) || !state.creationCharacters.some(item => item.locked)) {
    notify('请先把至少一个势力和一个角色定稿。', 'error');
    return;
  }
  const ratio = plan.volume_ratio || '';
  const count = (ratio.match(/[1-9]/g) || []).length || 3;
  openAction({
    title: plan.allocation ? '重新生成剧情分配' : '生成剧情分配',
    description: '只使用已定稿的势力与角色，把他们的目标、冲突和成长阶段分配到各卷；本卷字数预算由全书总字数与比例自动计算。',
    submit: '生成分配',
    fields: [
      numberField('total_word_count', '全书总字数', plan.total_word_count || 300000, 1000, 10000000),
      {name: 'volume_ratio', label: '分卷比例（343/352/3223；留空=按总卷数等分）', type: 'text',
        value: ratio, maxlength: 20, placeholder: '例如 343'},
      numberField('volume_count', '总卷数（无比例时等分）', count, 2, 5),
      noteField,
    ],
    useModel: true,
    taskPath: `/creation-plans/${plan.id}/allocate/tasks`,
  });
}

async function startAllCreationOutlines() {
  try {
    const job = await post(`/creation-plans/${state.creationPlan.id}/outlines/tasks`, {});
    recordJob(job);
    notify('已提交全部卷大纲任务，每卷会单独显示在任务中心。');
  } catch (error) {
    notify(`提交失败：${error.message}`, 'error');
  }
}

async function startCreationVolumeOutline(volume) {
  try {
    const job = await post(`/creation-plans/${state.creationPlan.id}/volumes/${volume.volume_number}/outline/tasks`,
      {instruction: ''});
    recordJob(job);
    notify(`已提交第 ${volume.volume_number} 卷大纲任务，完成后可在任务中心或大纲页查看。`);
  } catch (error) {
    notify(`提交失败：${error.message}`, 'error');
  }
}

function startCreationCalibration() {
  const plan = state.creationPlan;
  openAction({
    title: '校准前10章',
    description: '读取已写正文与剧情分配，判断目标、角色弧线、势力推进、节奏和字数是否按计划落地，并调整未写的后续卷。',
    submit: '开始校准',
    fields: [numberField('chapter_limit', '校准章数', 10, 1, 30), noteField],
    useModel: true,
    taskPath: `/creation-plans/${plan.id}/calibrate/tasks`,
  });
}

function creationCalibrationPanel() {
  const calibration = state.creationPlan?.allocation?.calibration;
  const findings = calibration?.findings || [];
  return panel('前10章校准', stack(
    muted('用已写正文校准计划；只调整当前卷之后的未写卷，并把报告回写到下一卷台账。'),
    calibration ? muted(`结论：${creationShortText(calibration.summary, 160)}`) : muted('还没有校准报告。'),
    calibration && findings.length ? muted(`共 ${findings.length} 项校准发现，点击「查看完整报告」查看全文。`) : null,
    (calibration?.next_actions || []).length
      ? muted(`下一步：${creationShortText((calibration.next_actions || []).join('；'), 140)}`) : null,
    actions(
      button('查看完整报告', () => openCreationCalibrationDetail(calibration), 'secondary',
        !calibration || !findings.length),
      button('校准前10章', startCreationCalibration, 'primary'))));
}

function openCreationCalibrationDetail(calibration) {
  const findings = calibration?.findings || [];
  const cards = findings.map(item => element('div', {class: 'creation-card'}, stack(
    element('div', {class: 'hero-meta'}, pill(item.area),
      pill(item.verdict === 'on_track' ? '按计划' : item.verdict === 'ahead' ? '超前' :
        item.verdict === 'behind' ? '滞后' : '偏离', item.verdict === 'off_track')),
    item.planned ? muted(`计划：${item.planned}`) : null,
    item.actual ? prose(`实际：${item.actual}`) : null,
    item.suggestion ? muted(`建议：${item.suggestion}`) : null)));
  overviewParameterDialog('前10章校准报告', stack(
    prose(`结论：${calibration?.summary || '未填写'}`),
    ...cards,
    (calibration?.next_actions || []).length
      ? prose(`下一步：${(calibration.next_actions || []).join('；')}`) : null));
}

function creationAllocationPanel() {
  const allocation = state.creationPlan?.allocation;
  const volumes = allocation?.volumes || [];
  const lockedFactions = state.creationFactions.filter(item => item.locked).length;
  const lockedCharacters = state.creationCharacters.filter(item => item.locked).length;
  const rawRatio = String(state.creationPlan?.volume_ratio || state.project?.volume_ratio || '').replace(/\D/g, '');
  const total = Number(state.creationPlan?.total_word_count || state.project?.target_word_count || 0);
  const weights = [...rawRatio].map(Number);
  const budgetVolumes = weights.length ? weights.map((weight, index) => {
    const sum = weights.reduce((left, right) => left + right, 0);
    const words = sum ? Math.round(total * weight / sum) : 0;
    return {number: index + 1, words, chapters: words ? Math.max(1, Math.round(words / 3000)) : 0};
  }) : [];
  const appearanceErrors = state.creationCharacters.filter(item => item.locked).flatMap(item => {
    const draft = item.draft || {};
    const debut = Number(draft.debut_volume || 1);
    const setup = Number(draft.setup_volume || 0);
    const limit = Math.max(1, budgetVolumes.length);
    const errors = [];
    if (budgetVolumes.length && debut > limit) errors.push(`${item.name} 出场卷 ${debut} 超出 ${limit} 卷`);
    if (setup && debut && setup >= debut) errors.push(`${item.name} 铺垫卷 ${setup} 不早于出场卷 ${debut}`);
    return errors;
  });
  const canAllocate = lockedFactions > 0 && lockedCharacters > 0 && !appearanceErrors.length;
  const cards = volumes.map(volume => element('article', {class: 'creation-card'}, stack(
    element('div', {class: 'hero-meta'}, element('strong', {}, `第 ${volume.volume_number} 卷 · ${volume.title || ''}`),
      pill(`${Number(volume.word_budget || 0).toLocaleString()} 字`),
      volume.chapter_target ? pill(`约 ${volume.chapter_target} 章`) : null),
    prose(`目标：${volume.goal}`),
    prose(`冲突：${volume.main_conflict}`),
    prose(`高潮：${volume.climax}`),
    prose(`卷末钩子：${volume.ending_hook}`),
    (volume.character_arcs || []).length ? muted(`角色弧线：${volume.character_arcs.map(item =>
      `${item.character}（${item.stage}）`).join('；')}`) : null,
    (volume.faction_goals || []).length ? muted(`势力推进：${volume.faction_goals.map(item =>
      `${item.faction}→${item.goal}`).join('；')}`) : null,
    (volume.must_events || []).length ? muted(`必含事件：${volume.must_events.join('；')}`) : null,
    actions(button('生成本卷大纲', () => void startCreationVolumeOutline(volume), 'primary')))));
  return panel(`剧情分配（${volumes.length} 卷）`, stack(
    muted(`已定稿：势力 ${lockedFactions} 个、角色 ${lockedCharacters} 个。分配只使用定稿实体；生成后可在下一阶段写入大纲简报。`),
    budgetVolumes.length ? stack(muted('按当前比例与总字数预估：'),
      element('div', {class: 'hero-meta'}, ...budgetVolumes.map(item =>
        pill(`第 ${item.number} 卷 ${item.words.toLocaleString()} 字 / 约 ${item.chapters} 章`)))) : null,
    appearanceErrors.length ? stack(panel('角色出场/铺垫校验', stack(
      ...appearanceErrors.map(error => muted(`· ${error}`))))) : null,
    allocation?.summary ? prose(`总览：${allocation.summary}`) : null,
    actions(button(allocation ? '重新生成分配' : '生成剧情分配', startCreationAllocation,
      'primary', !canAllocate),
    button('生成全部卷大纲', () => void startAllCreationOutlines(), 'secondary', !volumes.length)),
    ...(cards.length ? cards : [muted(canAllocate ? '还没有剧情分配。' : '先定稿至少一个势力和一个角色。')])));
}

async function generateContinuationOptions() {
  const plan = state.creationPlan;
  if (!plan || state.creationContinuationLoading) return;
  state.creationContinuationLoading = true;
  render();
  try {
    const data = await api(`/creation-plans/${plan.id}/continuation/options`, {method: 'POST', data: {}});
    state.creationContinuation = data.previous || null;
    state.creationContinuationOptions = data.options || [];
    state.creationContinuationSelected = -1;
  } catch (error) {
    notify(`续接方向生成失败：${error.message}`, 'error');
  } finally {
    state.creationContinuationLoading = false;
    render();
  }
}

function useContinuationOption(option) {
  outlineDialog({
    volumeTheme: `${option.title}：${option.premise}`,
    plotProgression: option.bridge,
    instruction: `承上启下：${option.bridge}
开篇压力：${option.hook}`,
  });
}

function continuationView() {
  const previous = state.creationContinuation;
  const options = state.creationContinuationOptions;
  const cards = options.map((option, index) => element('article', {
    class: 'creation-card continuation-card',
    'aria-current': index === state.creationContinuationSelected ? 'true' : null,
  }, stack(
    element('div', {class: 'hero-meta'}, element('strong', {}, option.title), pill(`方向 ${index + 1}`)),
    prose(option.premise),
    muted(`承上：${option.bridge}`),
    muted(`开卷压力：${option.hook}`),
    actions(button('采用此方向生成下一卷大纲', () => useContinuationOption(option), 'primary')))));
  return element('div', {class: 'workshop continuation-workshop'}, stack(
    panel('创作工作台 · 续接上一卷', stack(
      muted('已检测到这本书已有分卷大纲。这里不再从世界观开始，而是读取上一卷的节点、代价和卷末钩子，生成下一卷的承上启下方向。'),
      actions(button('＋ 新建小说', openWizard, 'secondary'),
        button('返回大纲', () => activate('outline'), 'secondary'),
        button(state.creationContinuationLoading ? '正在分析…' : options.length ? '重新生成方向' : '分析上一卷并生成 3—4 个方向',
          () => void generateContinuationOptions(), 'primary', state.creationContinuationLoading)))),
    previous ? panel(`上一卷 · 第 ${previous.volume_number} 卷 ${previous.title || ''}`, stack(
      muted(`主冲突：${previous.main_conflict || '未记录'}`),
      muted(`卷末钩子：${previous.ending_hook || '未记录'}`),
      ...(previous.beats || []).slice(-4).map(beat => muted(`节点：${beat.title} · ${beat.summary}`)))) : null,
    options.length ? panel('承上启下的方向', stack(
      muted('选一个方向，填入下一卷主题后进入现有大纲生成流程；也可以先返回大纲自行规划。'),
      ...cards)) : panel('等待生成', muted('点上方按钮，读取上一卷节点后生成 3—4 个方向。'))));
}

function creationTemplateToggle(kind, id, checked) {
  const target = kind === 'world' ? state.workshopWorldSelection
    : kind === 'character' ? state.workshopCharacterSelection : state.workshopPlotSelection;
  if (checked) target.add(String(id)); else target.delete(String(id));
}

async function saveWorkshopTemplates() {
  const plan = state.creationPlan;
  if (!plan || state.workshopTemplateSaving) return;
  state.workshopTemplateSaving = true;
  try {
    const updated = await api(`/creation-plans/${plan.id}/template-refs`, {
      method: 'PUT', data: {
        world_ids: [...state.workshopWorldSelection].map(Number).filter(Number.isFinite),
        character_ids: [...state.workshopCharacterSelection].map(Number).filter(Number.isFinite),
        plot_ids: [...state.workshopPlotSelection].map(Number).filter(Number.isFinite),
      },
    });
    state.creationPlan = updated;
    notify('创作模板选择已保存，后续生成会参考。');
  } catch (error) {
    notify(`模板选择保存失败：${error.message}`, 'error');
  } finally {
    state.workshopTemplateSaving = false;
    render();
  }
}

function creationTemplatePanel() {
  const worlds = state.workshopWorldTemplates || [];
  const characters = state.workshopCharacterTemplates || [];
  const plots = state.workshopPlotTemplates || [];
  if (!worlds.length && !characters.length && !plots.length) {
    return panel('创作模板', stack(
      muted('还没有可用的角色/剧情模板。'),
      actions(button('去角色模板库', openCharacterTemplateLibrary, 'secondary'),
        button('去剧情模板库', openPlotTemplateLibrary, 'secondary'))));
  }
  const groups = [
    ['world', `世界观模板（${worlds.length}）`, worlds],
    ['character', `角色模板（${characters.length}）`, characters],
    ['plot', `剧情模板（${plots.length}）`, plots],
  ];
  const currentTab = groups.some(([key]) => key === state.creationWorkTemplateTab)
    ? state.creationWorkTemplateTab : 'world';
  state.creationWorkTemplateTab = currentTab;
  const active = groups.find(([key]) => key === currentTab);
  const pageSize = 12;
  const pageCount = Math.max(1, Math.ceil(active[2].length / pageSize));
  const page = Math.min(Math.max(1, Number(state.creationWorkTemplatePage) || 1), pageCount);
  state.creationWorkTemplatePage = page;
  const rows = active[2].slice((page - 1) * pageSize, page * pageSize).map(item => {
    const checked = state[`workshop${currentTab === 'world' ? 'World' : currentTab === 'character' ? 'Character' : 'Plot'}Selection`]
      .has(String(item.id));
    const toggle = event => creationTemplateToggle(currentTab, item.id, event.target.checked);
    return element('label', {class: 'creation-template-option'},
      element('input', {type: 'checkbox', checked, change: toggle}),
      element('strong', {}, item.name),
      currentTab === 'world' ? (item.genre ? muted(item.genre) : null)
        : currentTab === 'character'
          ? element('div', {class: 'hero-meta'},
              item.role_position ? pill(item.role_position) : item.category ? pill(item.category) : null,
              item.lead_candidate ? pill('可作主角') : null)
          : element('div', {class: 'hero-meta'},
              item.template_type ? pill(item.template_type) : null,
              item.source ? muted(item.source) : null));
  });
  return panel('创作模板', stack(
    muted('勾选后保存，世界观、势力、角色和剧情分配生成时会参考；只借结构，不照搬专名。'),
    element('div', {class: 'new-novel-stage4-tabs'},
      ...groups.map(([key, label]) => button(label, () => {
        state.creationWorkTemplateTab = key;
        state.creationWorkTemplatePage = 1;
        render();
      }, currentTab === key ? 'primary' : 'secondary'))),
    rows.length ? element('div', {class: 'creation-template-list two'}, ...rows)
      : muted('当前类型暂无模板。'),
    pageCount > 1 ? element('div', {class: 'template-pager'},
      button('上一页', () => { state.creationWorkTemplatePage = page - 1; render(); }, 'secondary', page <= 1),
      muted(`第 ${page} / ${pageCount} 页`),
      button('下一页', () => { state.creationWorkTemplatePage = page + 1; render(); }, 'secondary', page >= pageCount)) : null,
    actions(button('保存模板选择', () => void saveWorkshopTemplates(), 'primary', state.workshopTemplateSaving))));
}

function creationWorkTabs() {
  const allocationCount = (state.creationPlan?.allocation?.volumes || []).length;
  const tabs = [
    ['seed', '世界观种子'],
    ['templates', '创作模板'],
    ['factions', `势力草稿（${state.creationFactions.length}）`],
    ['characters', `角色草稿（${state.creationCharacters.length}）`],
    ['allocate', `剧情分配${allocationCount ? `（${allocationCount} 卷）` : ''}`],
    ['calibrate', '前10章校准'],
  ];
  if (!tabs.some(([key]) => key === state.creationWorkPanel)) state.creationWorkPanel = 'seed';
  return element('div', {class: 'new-novel-stage4-tabs creation-work-tabs'},
    ...tabs.map(([key, label]) => button(label, () => {
      state.creationWorkPanel = key;
      render();
    }, state.creationWorkPanel === key ? 'primary' : 'secondary')));
}

function creationWorkPanelContent() {
  if (state.creationWorkPanel === 'templates') return creationTemplatePanel();
  if (state.creationWorkPanel === 'factions') return creationEntityPanel('faction');
  if (state.creationWorkPanel === 'characters') return creationEntityPanel('character');
  if (state.creationWorkPanel === 'allocate') return creationAllocationPanel();
  if (state.creationWorkPanel === 'calibrate') return creationCalibrationPanel();
  return creationSeedSummaryPanel();
}

function workshopView() {
  if (state.creationPlanLoading) return empty('正在读取创作工作台', '请稍候。');
  if (state.creationPlanError) return empty('创作工作台读取失败', state.creationPlanError,
    button('重试', () => void openWorkshop(), 'secondary'));
  const plan = state.creationPlan;
  if (!plan) return empty('创作工作台不可用', '请先打开一个作品。');
  if (state.creationMode === 'continuation') return continuationView();
  const seed = plan.world_seed || {};
  const header = element('div', {class: 'creation-work-head'},
    element('div', {},
      element('h2', {}, '创作工作台'),
      muted(plan.stage_constructs?.plot_skeleton
        ? '已带入新建小说阶段构造：直接在下方分页完成打磨、定稿和分配。'
        : '先建立最小世界观，再逐步补势力、人物和多轮打磨。')),
    actions(button('＋ 新建小说', openWizard, 'secondary'),
      state.creationMode === 'continuation' ? button('返回大纲', () => activate('outline'), 'secondary') : null,
      button('重新读取', () => void openWorkshop(), 'secondary')));
  if (!plan.world_seed || state.creationSeedEditing) {
    return element('div', {class: 'workshop seed-workshop'}, stack(header, creationSeedPanel()));
  }
  return element('div', {class: 'workshop'}, stack(
    header,
    creationWorkTabs(),
    creationWorkPanelContent()));
}

function outlineView() {
  if (!state.outlines.length) return empty('还没有大纲', state.worlds.length === 1 ?
    '大纲统一在创作工作台生成，请完成设定与剧情分配后继续。' : '需要先为项目设置唯一的当前世界观。',
  actions(button('去创作工作台', openWorkshop, 'primary', state.busy)));
  if (state.outlineError) return empty('分卷读取失败', state.outlineError, button('重试', () => loadOutline(state.outline?.id)));
  if (!state.volumes) return empty('正在读取分卷', '请稍候。');
  if (!state.volumes.length) return empty('还没有分卷', '请到创作工作台生成大纲。',
    actions(button('去创作工作台', openWorkshop, 'primary', state.busy)));
  const list = element('div', {class: 'chapter-list'}, ...state.volumes.map(volume =>
    element('button', {type: 'button', class: 'chapter-list-item',
      'aria-current': String(volume.id === state.volume?.id),
      click: () => loadVolume(volume.id)},
    element('span', {class: 'chapter-list-no'}, `第 ${volume.volume_number} 卷`),
    element('strong', {}, volume.title || '未命名分卷'),
    element('small', {}, volume.target_word_min || volume.target_word_max
      ? `${volume.target_word_min || '未设'}—${volume.target_word_max || '未设'} 字` : '未设目标字数'))));
  const side = element('section', {class: 'panel chapter-side'},
    element('header', {class: 'panel-head'},
      element('div', {}, element('p', {class: 'eyebrow'}, '分卷目录'), element('h2', {}, `${state.volumes.length} 卷`)),
      actions(button('创作工作台', openWorkshop, 'secondary', state.busy), button('规划质量', openOutlineMetrics, 'secondary'))),
    list);
  return element('div', {class: 'chapter-layout outline-layout'}, side, outlineVolumePane());
}

async function loadChapters(offset = 0, selectedId = state.chapterId) {
  const token = key('chapters');
  if (!state.volumeIndex) void ensureVolumeIndex().then(() => render());
  Object.assign(state, {chapterLoading: true, chapterListError: null});
  render();
  try {
    const page = await api('/chapters', {filters: {project_id: state.project.id, limit: chapterPageSize, offset}});
    if (!current('chapters', token)) return;
    state.page = page;
    const next = selectedId ?? page.items[0]?.id;
    if (next) await loadChapter(next);
  } catch (error) {
    if (current('chapters', token)) state.chapterListError = error.message;
  } finally { if (current('chapters', token)) { state.chapterLoading = false; render(); } }
}

async function loadChapter(id) {
  const token = key('chapter');
  Object.assign(state, {chapterId: id, chapter: null, chapterError: null, chapterReadPage: 1});
  render();
  try {
    const row = await api(`/chapters/${id}`);
    if (current('chapter', token)) state.chapter = row;
  } catch (error) {
    if (current('chapter', token)) state.chapterError = error.message;
  } finally { if (current('chapter', token)) render(); }
}

function chapterConformanceView(report) {
  const verdicts = {aligned: '与本章契约一致', partial: '部分符合，需要调整', off_track: '偏离本章契约'};
  const categories = {missing_event: '缺失计划事件', extra_event: '新增未计划事件', forbidden_event: '出现禁止事件',
    state: '人物状态不符', foreshadow: '伏笔未落实', goal: '章节目标偏移', other: '其他'};
  return panel('章节符合度核对', stack(
    prose(report.summary || verdicts[report.verdict] || '核对完成'),
    element('div', {class: 'hero-meta'}, pill(verdicts[report.verdict] || '需关注', report.verdict !== 'aligned'),
      pill(`问题 ${report.issues?.length || 0} 项`)),
    ...(report.issues || []).map(issue => element('div', {class: 'report-issue'},
      element('div', {class: 'hero-meta'}, pill(categories[issue.category] || '符合度问题'),
        pill(issue.severity === 'major' ? '主要问题' : '细节建议', issue.severity === 'major')),
      prose(`文中依据：${issue.evidence}`), prose(`修改建议：${issue.suggestion}`))),
    ...(report.limitations || []).map(item => muted(item))));
}

const openingTypeNames = {dialogue: '对话引子', conflict: '冲突引子', countdown: '倒计时引子',
  flashforward: '闪前碎片', image: '意象引子', mystery: '神秘独白', scene: '场景引子'};
const hookTypeNames = {reveal: '突然揭示', crisis: '紧急危机', unfinished: '未完成动作', twist: '身份反转',
  dilemma: '两难选择', clue: '神秘线索', deadline: '时间限制', threat: '承诺或威胁', vanish: '离奇消失',
  subtext: '言外之意', image: '意象钩子', echo: '回声钩子', blank: '留白钩子'};

function chapterShapePills(chapter) {
  const opening = openingTypeNames[chapter.opening_type];
  const hook = hookTypeNames[chapter.hook_type];
  const conflicts = (chapter.fact_conflicts || []).length;
  return [
    opening ? pill(`章首：${opening}`) : pill('章首：未标注', true),
    hook ? pill(`章末：${hook}${chapter.hook_strength ? ` · 强度 ${chapter.hook_strength}` : ''}`)
      : pill('章末：未标注', true),
    conflicts ? pill(`事实矛盾 ${conflicts}`, true) : null,
  ].filter(Boolean);
}

function chapterContractView(contract) {
  const opening = contract.opening || {};
  const hook = contract.hook || {};
  return stack(
    prose(`第 ${contract.chapter_number} 章 · ${contract.title || '未命名章节'}`),
    element('div', {class: 'hero-meta'}, pill(contract.confirmed ? '作者已确认' : '由章节计划推导'),
      pill(`人物 ${contract.cast?.length || 0}`), pill(`伏笔 ${contract.foreshadows?.length || 0}`),
      pill(`章首：${opening.label || '未标注'}`, !opening.label),
      pill(`章末：${hook.label || '未标注'}${hook.strength ? ` · 强度 ${hook.strength}` : ''}`, !hook.label)),
    details(['一句话大纲', contract.theme || '未填写'],
      ['前章承接', contract.previous || '未填写'],
      ['本章主题', contract.current || '未填写'],
      ['下章钩子', contract.next || '未填写'],
      ['章节目标', contract.goal || '未填写'],
      ['必须发生', (contract.must_events || []).join('；') || '未填写'],
      ['禁止事件', (contract.forbidden_events || []).join('；') || '无'],
      ['读者获知', (contract.reader_learns || []).join('；') || '未填写'],
      ['章末状态', contract.exit_state || '未填写'],
      ['不得重复', (contract.must_not_repeat || []).join('；') || '无'],
      ['人物进入状态', (contract.entry_state || []).map(row => `${row.name}：${row.current_state || '未记录'}`).join('；') || '未记录'],
      ['关联伏笔', (contract.foreshadows || []).map(row => `${row.title}（${row.status}）`).join('；') || '未关联'],
      ['限制', (contract.limitations || []).join('；') || '无']));
}

function chapterPlanView(plan, chapter) {
  const value = plan && typeof plan === 'object' ? plan : {};
  const contract = value.contract && typeof value.contract === 'object' ? value.contract : {};
  const theme = value.theme || chapter.summary || '';
  if (!theme && !Object.keys(contract).length && !(value.cast || []).length && !(value.scenes || []).length) {
    return prose('暂无章节规划。');
  }
  const importanceNames = {protagonist: '主角', important: '重要角色', supporting: '配角', passerby: '路人'};
  const presenceNames = {present: '出场', mentioned: '未出场·提及'};
  const mentionNames = {speech: '言语', memory: '回忆', record: '记录', other: '其他'};
  const block = (title, ...children) => element('section', {class: 'creation-card'},
    stack(element('strong', {}, title), ...children));
  const contractLines = [
    contract.previous ? ['前章承接', contract.previous] : null,
    contract.current ? ['本章主题', contract.current] : null,
    contract.next ? ['下章钩子', contract.next] : null,
    contract.goal ? ['章节目标', contract.goal] : null,
    (contract.must_events || []).length ? ['必须发生', contract.must_events.join('；')] : null,
    (contract.forbidden_events || []).length ? ['禁止事件', contract.forbidden_events.join('；')] : null,
    (contract.reader_learns || []).length ? ['读者获知', contract.reader_learns.join('；')] : null,
    contract.exit_state ? ['章末状态', contract.exit_state] : null,
    (contract.must_not_repeat || []).length ? ['不得重复', contract.must_not_repeat.join('；')] : null,
    contract.emotion_target ? ['情绪落点', contract.emotion_target] : null,
  ].filter(Boolean);
  const positionLines = [
    value.chapter_function ? ['本章功能', value.chapter_function] : null,
    value.parent_node_id ? ['父节点', value.parent_node_id] : null,
    value.arc_id ? ['所属篇章', value.arc_id] : null,
    (value.thread_ids || []).length ? ['剧情线程', value.thread_ids.join('、')] : null,
  ].filter(Boolean);
  return stack(
    block('一句话大纲', prose(theme || '未填写')),
    positionLines.length
      ? block('章节定位', stack(...positionLines.map(([label, text]) => muted(`${label}：${text}`))))
      : null,
    block('章节契约', contractLines.length
      ? stack(...contractLines.map(([label, value]) => muted(`${label}：${value}`)))
      : muted('章节契约尚未生成。')),
    block('出场角色', (value.cast || []).length
      ? stack(...value.cast.map(entry => element('div', {class: 'hero-meta'},
        pill(entry.name || '未命名角色'),
        pill(presenceNames[entry.presence] || entry.presence || '出场'),
        entry.presence === 'mentioned' && entry.mention_type
          ? pill(`提及：${mentionNames[entry.mention_type] || entry.mention_type}`) : null,
        entry.importance ? pill(importanceNames[entry.importance] || entry.importance) : null)),
        ...value.cast.map(entry => muted(`${entry.name || '未命名角色'}：${entry.action || '未填写动作'}`)))
      : muted('未列出出场角色。')),
    block('场景', (value.scenes || []).length
      ? stack(...value.scenes.map((scene, index) => element('div', {class: 'creation-card'},
        element('div', {class: 'hero-meta'}, pill(`场景 ${index + 1}`),
          element('strong', {}, scene.name || '未命名场景')),
        scene.action ? prose(scene.action) : null,
        scene.scene_goal ? muted(`场景目标：${scene.scene_goal}`) : null,
        scene.opposing_force ? muted(`对抗力量：${scene.opposing_force}`) : null,
        scene.information_gap ? muted(`信息差：${scene.information_gap}`) : null,
        scene.scene_turn ? muted(`场景转折：${scene.scene_turn}`) : null,
        scene.scene_exit ? muted(`场景退出：${scene.scene_exit}`) : null,
        ...(scene.beats || []).map(beat => muted(
          `节拍${beat.beat_type ? `·${beat.beat_type}` : ''}：${beat.who || ''}${beat.action || ''}；${beat.result || ''}`)),
        ...(scene.dialogue || []).map(line => muted(`${line.speaker || '角色'}：${line.line || ''}`)))))
      : muted('未列出场景。')));
}

function openChapterPlan(chapter) {
  overviewParameterDialog('章节规划',
    element('div', {class: 'chapter-note-body'}, chapterPlanView(chapter.plan, chapter)));
}

async function openChapterContract(chapter) {
  try {
    const contract = await api(`/writing/chapters/${chapter.id}/contract`);
    overviewParameterDialog('章节契约', chapterContractView(contract));
  } catch (error) {
    notify(`章节契约读取失败：${error.message}`, 'error');
  }
}

function reviewView(report) {
  const checks = report.checks || [];
  const scores = report.scores;
  const scoreNames = [['opening', '开头'], ['plot', '情节'], ['character', '人物'], ['dialogue', '对话'],
    ['suspense', '悬念'], ['rhythm', '节奏'], ['showing', '展示'], ['language', '语言']];
  const total = scores ? scoreNames.reduce((sum, [key]) => sum + Number(scores[key] || 0), 0) : 0;
  return panel('审读建议', stack(
    scores ? element('div', {class: 'hero-meta'},
      ...scoreNames.map(([key, name]) => pill(`${name} ${scores[key] ?? 0}`)),
      pill(`总分 ${total}/80`, total < 60)) : null,
    checks.length ? element('div', {class: 'report-checks'}, ...checks.map(check =>
      element('div', {class: 'report-issue'},
        pill(check.level === 'fix' ? '必须处理' : '机器建议', true), prose(check.message)))) : null,
    prose(report.summary), report.issues.map((issue) =>
      element('div', {class: 'report-issue'}, pill(issue.severity === 'major' ? '主要问题' : '细节建议', true),
        prose(`文中依据：${issue.evidence}`), prose(`修改建议：${issue.suggestion}`)))),
  '审读建议不会改动正文，可从任务中心再次查看。', pill(report.verdict === 'ready' ? '可以继续' : '建议修改', report.verdict !== 'ready'));
}

function splitChapterPages(text, limit = 270) {
  const paragraphs = String(text || '').split(/\n+/).map(part => part.trim()).filter(Boolean);
  if (!paragraphs.length) return [''];
  const pages = [];
  let current = '';
  for (const paragraph of paragraphs) {
    const candidate = current ? `${current}\n\n${paragraph}` : paragraph;
    if (candidate.length <= limit) {
      current = candidate;
      continue;
    }
    if (current) {
      pages.push(current);
      current = '';
    }
    if (paragraph.length > limit) {
      for (let offset = 0; offset < paragraph.length; offset += limit) {
        pages.push(paragraph.slice(offset, offset + limit));
      }
    } else {
      current = paragraph;
    }
  }
  if (current) pages.push(current);
  return pages.length ? pages : [''];
}

function chapterReaderPane() {
  if (!state.chapterId) return empty('选择一章', '在左侧点选章节，右侧显示正文与操作。');
  if (state.chapterError) return empty('章节读取失败', state.chapterError, button('重试', () => loadChapter(state.chapterId)));
  const chapter = state.chapter;
  if (!chapter || chapter.id !== state.chapterId) return empty('正在读取章节', '请稍候。');
  const hasContent = Boolean((chapter.content || '').trim());
  const canEdit = ['planned', 'draft'].includes(chapter.status);
  const report = state.reviews.get(chapter.id);
  const locked = state.busy || state.worlds.length !== 1;
  const volume = chapterVolume(chapter);
  const contentPages = hasContent ? splitChapterPages(chapter.content) : [];
  const contentPage = Math.min(Math.max(1, Number(state.chapterReadPage) || 1), Math.max(1, contentPages.length));
  return element('section', {class: 'panel chapter-main'},
    element('header', {class: 'chapter-main-head'},
      element('h2', {class: 'chapter-main-title'}, `第 ${chapter.chapter_number} 章 · ${chapter.title || '未命名章节'}`),
      element('div', {class: 'hero-meta'},
        pill(statusNames[chapter.status] ?? '未知状态'), pill(`${chapter.word_count ?? 0} 字`),
        chapter.summary || chapter.plan?.theme ? element('button', {type: 'button', class: 'pill pill-button',
          title: '查看完整章节规划', click: () => openChapterPlan(chapter)}, '章节规划') : null,
        chapter.actual_summary ? element('button', {type: 'button', class: 'pill pill-button',
          title: '查看事后摘要', click: () => overviewParameterDialog('事后摘要',
            element('div', {class: 'chapter-note-body'}, prose(chapter.actual_summary)))}, '事后摘要') : null,
        volume ? element('button', {type: 'button', class: 'pill pill-button',
          title: `${volume.title || '未命名分卷'} · 打开该卷大纲`,
          click: () => openOutlineVolume(volume.id)}, `大纲：第 ${volume.volume_number} 卷`) : null,
        ...chapterShapePills(chapter),
        readOnlyProject() ? pill('只读作品', true) : null),
      actions(
        !hasContent ? mutationButton('生成正文', () => draftDialog(chapter), 'primary', locked) : null,
        hasContent ? mutationButton('润色正文', () => draftDialog(chapter, 'polish'), 'secondary', locked) : null,
        hasContent ? mutationButton('减弱 AI 痕迹', () => humanizeDialog(chapter), 'secondary', locked) : null,
        hasContent ? mutationButton('续写本章', () => continueChapterDialog(chapter), 'secondary', locked) : null,
        hasContent ? mutationButton('重写正文', () => draftDialog(chapter, 'rewrite'), 'secondary', locked) : null,
        canEdit ? mutationButton('编辑章节', () => editDialog(chapter), 'secondary', state.busy) : null,
        hasContent ? mutationButton('分析人物进展', () => progressAnalysisDialog(chapter), 'secondary', locked) : null,
        hasContent ? mutationButton('符合度核对', () => conformanceDialog(chapter), 'secondary', locked) : null,
        hasContent ? mutationButton('审读本章', () => reviewDialog(chapter), 'secondary', locked) : null,
        hasContent ? mutationButton('生成事后摘要', () => chapterSummaryDialog(chapter), 'secondary', locked) : null,
        button('查看章节契约', () => openChapterContract(chapter), 'secondary'))),
    element('div', {class: 'chapter-main-body'},
      hasContent ? element('article', {class: 'reader reader-pane', 'aria-label': '章节正文'},
        contentPages[contentPage - 1]) :
        muted('正文还没开始。可以生成初稿，也可以手动写。'),
      contentPages.length > 1 ? localPaging(contentPage, contentPages.length,
        page => { state.chapterReadPage = page; render(); }) : null,
      report ? reviewView(report) : null));
}

function chapterView() {
  if (state.chapterListError) return empty('章节读取失败', state.chapterListError, button('重试', () => loadChapters()));
  if (!state.page) return empty('正在读取章节', '请稍候。');
  const page = state.page;
  if (!page.items.length && !page.offset) return empty('还没有章节', '到「大纲与分卷」选中一卷，再让章节规划师生成章节。',
    button('前往大纲与分卷', () => activate('outline'), 'primary'));
  const total = Math.max(page.total ?? 0, page.offset + page.items.length);
  const totalPages = Math.max(1, Math.ceil(total / chapterPageSize));
  const pageNo = Math.floor(page.offset / chapterPageSize) + 1;
  const list = element('div', {class: 'chapter-list'}, ...page.items.map(item =>
    element('button', {type: 'button', class: 'chapter-list-item',
      'aria-current': String(item.id === state.chapterId),
      click: () => loadChapter(item.id)},
    element('span', {class: 'chapter-list-no'}, `第 ${item.chapter_number} 章`),
    element('strong', {}, item.title || '未命名'),
    element('small', {}, statusNames[item.status] ?? '未知状态'))));
  const jump = element('input', {type: 'number', min: 1, max: totalPages, value: String(pageNo),
    class: 'page-jump', 'aria-label': '跳转页码'});
  const jumpTo = () => {
    const wanted = Math.min(totalPages, Math.max(1, Number(jump.value) || 1));
    jump.value = String(wanted);
    if (wanted !== pageNo) loadChapters((wanted - 1) * chapterPageSize, null);
  };
  jump.addEventListener('keydown', event => {
    if (event.key === 'Enter') {
      event.preventDefault();
      jumpTo();
    }
  });
  const paging = element('div', {class: 'chapter-paging'},
    button('上一页', () => loadChapters(page.offset - chapterPageSize, null), 'secondary', pageNo <= 1 || state.chapterLoading),
    element('span', {class: 'page-indicator'}, `${pageNo} / ${totalPages}`),
    button('下一页', () => loadChapters(page.offset + chapterPageSize, null), 'secondary', pageNo >= totalPages || state.chapterLoading),
    element('label', {class: 'page-jump-label'}, '跳转', jump),
    button('前往', jumpTo, 'secondary', totalPages <= 1));
  const side = element('section', {class: 'panel chapter-side'},
    element('header', {class: 'panel-head'}, element('div', {},
      element('p', {class: 'eyebrow'}, '章节目录'),
      element('h2', {}, `${total} 章`))),
    list,
    paging);
  return element('div', {class: 'chapter-page'},
    element('div', {class: 'chapter-layout'}, side, chapterReaderPane()));
}

const healthLevelNames = {fix: '必须处理', advise: '建议核对', note: '提示', pass: '通过'};

function healthRowKey(row) {
  return `${row.kind}|${row.chapter ?? ''}|${String(row.detail || '').slice(0, 80)}`;
}

function healthStorageKey() {
  return state.project ? `aitxt.healthIgnored.${state.project.id}` : 'aitxt.healthIgnored';
}

function loadHealthIgnored() {
  try {
    return new Set(JSON.parse(localStorage.getItem(healthStorageKey()) || '[]'));
  } catch {
    return new Set();
  }
}

function saveHealthIgnored() {
  try {
    localStorage.setItem(healthStorageKey(), JSON.stringify([...state.healthIgnored]));
  } catch {
    // 本地存储不可用时只在本次会话里生效。
  }
}

function toggleHealthDone(row) {
  const key = healthRowKey(row);
  if (state.healthIgnored.has(key)) state.healthIgnored.delete(key);
  else state.healthIgnored.add(key);
  saveHealthIgnored();
  render();
}

function setHealthFilter(patch) {
  Object.assign(state.healthFilter, patch);
  state.healthPage = 1;
  render();
}

function healthVisibleRows(report) {
  const filter = state.healthFilter || {};
  const from = Number(filter.from) || 0;
  const to = Number(filter.to) || 0;
  const keyword = String(filter.q || '').trim();
  return (report.findings || []).filter(row => {
    if (filter.level && filter.level !== 'all' && row.level !== filter.level) return false;
    if (filter.kind && filter.kind !== 'all' && row.kind !== filter.kind) return false;
    if (filter.unhandled !== false && state.healthIgnored.has(healthRowKey(row))) return false;
    if (from && (row.chapter || 0) < from) return false;
    if (to && (row.chapter || 0) > to) return false;
    if (keyword && !String(row.detail || '').includes(keyword) &&
        !String(row.title || '').includes(keyword)) return false;
    return true;
  });
}

async function healthJumpToChapter(row) {
  if (!row.chapter_id) {
    notify('这条结论没有对应章节，无法跳转。', 'error');
    return;
  }
  await activate('chapters');
  await loadChapter(row.chapter_id);
}

const healthFixableKinds = new Set(['quote', 'words', 'summary', 'fact', 'voice', 'ending',
  'rhythm', 'dialogue', 'repeats', 'shape']);

async function healthRepair(rows) {
  const picked = rows || [];
  if (!picked.length) {
    notify('请先勾选要修复的结论（或用结论行上的「AI 修复」）。', 'error');
    return;
  }
  const items = picked.filter(row => row.chapter_id && healthFixableKinds.has(row.kind))
    .map(row => ({kind: row.kind, level: row.level, chapter: row.chapter,
      chapter_id: row.chapter_id, detail: row.detail}));
  if (!items.length) {
    const noChapter = picked.filter(row => !row.chapter_id).length;
    notify(noChapter
      ? `选中的 ${noChapter} 条结论缺少章节定位：请点「重新体检」后再修。`
      : '选中的结论不属于可自动修复类型（章号连续性等跨章问题需要手工处理）。', 'error');
    return;
  }
  setBusy('正在提交体检修复…');
  try {
    const job = await post(`/writing/projects/${state.project.id}/health/fixes/tasks`,
      {items: items.slice(0, 20)});
    recordJob(job);
    notify(`已提交 ${items.length} 条结论的 AI 修复，完成后回体检页重新体检即可核对。`);
    void openProgress(job.id);
  } catch (error) {
    notify(`提交修复失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

async function loadHumanizeScan() {
  if (!state.project || state.humanizeLoading) return;
  state.humanizeLoading = true;
  state.humanizePage = 1;
  render();
  try {
    const data = await api(`/writing/projects/${state.project.id}/ai-tells`);
    state.humanizeRows = data.chapters || [];
    state.humanizeSelected = new Set();
    notify(`已扫描 ${state.humanizeRows.length} 章，高痕迹 ${data.high_count ?? 0} 章。`);
  } catch (error) {
    state.humanizeRows = [];
    notify(`AI 痕迹扫描失败：${error.message}`, 'error');
  } finally {
    state.humanizeLoading = false;
    render();
  }
}

function toggleHumanizeRow(chapterId) {
  const selected = state.humanizeSelected || new Set();
  if (selected.has(chapterId)) selected.delete(chapterId);
  else selected.add(chapterId);
  state.humanizeSelected = selected;
  render();
}

function selectHumanizeRows(predicate) {
  const rows = state.humanizeRows || [];
  state.humanizeSelected = new Set(rows.filter(predicate).map(row => row.chapter_id));
  render();
}

async function startBatchHumanize() {
  const ids = [...(state.humanizeSelected || new Set())];
  if (!ids.length) {
    notify('请先勾选要消痕的章节。', 'error');
    return;
  }
  if (ids.length > 20) {
    notify('一次最多 20 章，请分批提交。', 'error');
    return;
  }
  setBusy('正在提交批量消痕…');
  try {
    const job = await post(`/writing/projects/${state.project.id}/humanize/tasks`,
      {chapter_ids: ids, strength: state.humanizeStrength || 'standard'});
    recordJob(job);
    notify(`已提交 ${ids.length} 章的 AI 消痕，完成后回本页重新扫描即可对比。`);
    void openProgress(job.id);
  } catch (error) {
    notify(`提交消痕失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

async function humanizeOne(row) {
  setBusy('正在提交本章消痕…');
  try {
    const job = await post(`/writing/chapters/${row.chapter_id}/humanize/tasks`,
      {strength: state.humanizeStrength || 'standard'});
    recordJob(job);
    notify(`已提交第 ${row.chapter_number} 章的 AI 消痕。`);
    void openProgress(job.id);
  } catch (error) {
    notify(`提交消痕失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function humanizeLevelName(level) {
  return {fix: '必须处理', advise: '建议消痕', ok: '干净', note: '轻微'}[level] || level;
}

function humanizePage() {
  const rows = state.humanizeRows;
  if (rows === null || state.humanizeLoading) {
    return panel('AI 消痕 · 批量检查', stack(
      muted(state.humanizeLoading ? '正在扫描全书 AI 痕迹…' : '扫描整本书的 AI 痕迹，再挑选章节批量消痕。扫描不调用模型，消痕才调用。'),
      actions(button('开始扫描', loadHumanizeScan, 'primary', state.humanizeLoading || state.busy))));
  }
  const selected = state.humanizeSelected || new Set();
  const threshold = Math.max(0, Number(state.humanizeThreshold ?? 3));
  const onlyAbove = state.humanizeOnlyAbove !== false;
  const above = rows.filter(row => numberOrZero(row.total) > threshold);
  const visible = onlyAbove ? above : rows;
  const pageSize = 2;
  const totalPages = Math.max(1, Math.ceil(visible.length / pageSize));
  const pageNo = Math.min(Math.max(1, Number(state.humanizePage) || 1), totalPages);
  const pageRows = visible.slice((pageNo - 1) * pageSize, pageNo * pageSize);
  const total = rows.reduce((sum, row) => sum + numberOrZero(row.total), 0);
  const strength = element('select', {class: 'health-filter-select', 'aria-label': '消痕力度',
    change: event => { state.humanizeStrength = event.target.value; render(); }},
  element('option', {value: 'standard', selected: (state.humanizeStrength || 'standard') === 'standard'},
    '标准：按规则全面处理'),
  element('option', {value: 'light', selected: state.humanizeStrength === 'light'}, '轻度：只处理最重的几条'));
  const thresholdInput = element('input', {class: 'health-filter-input health-filter-number', type: 'number',
    min: 0, max: 200, value: String(threshold), 'aria-label': '痕迹条数阈值',
    change: event => {
      state.humanizeThreshold = Math.max(0, Number(event.target.value) || 0);
      state.humanizePage = 1;
      try { localStorage.setItem('aitxt.humanizeThreshold', String(state.humanizeThreshold)); } catch { /* optional */ }
      render();
    }});
  const onlyAboveBox = element('label', {class: 'health-filter-check'},
    element('input', {type: 'checkbox', checked: onlyAbove,
      change: event => { state.humanizeOnlyAbove = event.target.checked; state.humanizePage = 1; render(); }}),
    `只看超过 ${threshold} 条的章节`);
  return stack(
    panel('AI 消痕 · 批量检查', stack(
      element('div', {class: 'hero-meta'},
        pill(`已写 ${rows.length} 章`), pill(`总痕迹 ${total} 处`),
        pill(`超出 ${threshold} 条 ${above.length} 章`, above.length > 0),
        pill(`当前显示 ${visible.length} 章`),
        pill(`已选 ${selected.size} 章`, selected.size > 0)),
      element('div', {class: 'health-bulk'},
        thresholdInput,
        onlyAboveBox,
        button('全选当前结果', () => selectHumanizeRows(row => visible.includes(row)), 'secondary'),
        button(`只选超出 ${threshold} 条`, () => selectHumanizeRows(row => numberOrZero(row.total) > threshold),
          'secondary'),
        button('清空选择', () => { state.humanizeSelected = new Set(); render(); }, 'secondary'),
        strength,
        button(`批量消痕（${selected.size} 章）`, startBatchHumanize, 'primary',
          state.busy || !selected.size)),
      muted('消痕只改表达：人物、数字、时间、地点、因果与伏笔保留；每章单独调用，单章失败不影响其他章。'),
      visible.length ? stack(element('div', {class: 'health-findings'}, ...pageRows.map(row => {
        const count = numberOrZero(row.total);
        const tone = count > threshold * 4 ? 'fix' : count > threshold ? 'advise' : 'note';
        return element('div', {class: `report-issue level-${tone}`},
          element('div', {class: 'health-issue-head'},
            element('input', {type: 'checkbox', checked: selected.has(row.chapter_id),
              'aria-label': '选中本章', change: () => toggleHumanizeRow(row.chapter_id)}),
            element('strong', {}, `第 ${row.chapter_number} 章 ${row.title || ''}`),
            pill(`${row.chars} 字`),
            pill(`痕迹 ${count} 处`, count > threshold),
            pill(`每千字 ${row.per_1000} 处`),
            pill(humanizeLevelName(row.level)),
            button('查看', () => healthJumpToChapter({chapter_id: row.chapter_id, chapter: row.chapter_number}),
              'secondary'),
            button('消痕', () => humanizeOne(row), 'secondary', state.busy)),
          prose((row.labels || []).length ? `主要痕迹：${row.labels.join('、')}` : '没有明显 AI 痕迹。'));
      })),
        localPaging(pageNo, totalPages, page => { state.humanizePage = page; render(); })) : prose(onlyAbove
        ? `没有超过 ${threshold} 条 AI 痕迹的章节；勾掉「只看超过 ${threshold} 条的章节」可以查看全部。`
        : '还没有已写正文的章节。'),
      '扫描只做确定性统计（对比句、总结腔、套路神态、惯性副词、泛化比喻、破折号、省略号、单句成段）。')),
  );
}
function numberOrZero(value) {
  return Number(value) || 0;
}
function healthPage() {
  if (state.healthLoading && !state.healthReport) {
    return panel('全书体检 · 确定性检查', muted('正在做确定性检查…'));
  }
  const report = state.healthReport;
  if (!report) {
    return panel('全书体检 · 确定性检查', stack(
      muted('还没有体检结果。体检只做可复现的统计，不调用模型。'),
      actions(button('开始体检', loadHealthReport, 'primary', state.healthLoading))));
  }
  const stats = report.stats || {};
  const diff = state.healthDiff;
  const delta = diff?.stats_delta || {};
  const filter = state.healthFilter || {};
  const rows = healthVisibleRows(report);
  const total = (report.findings || []).length;
  const done = (report.findings || []).filter(row => state.healthIgnored.has(healthRowKey(row))).length;
  const byLevel = {fix: 0, advise: 0, note: 0};
  for (const row of rows) if (byLevel[row.level] !== undefined) byLevel[row.level] += 1;
  const checks = report.checks || [];
  const kinds = checks.filter(check => check.count > 0);
  const consistencyInfo = report.consistency || {};
  const coverage = consistencyInfo.coverage || {};
  const coverageStale = Number(coverage.stale || 0);
  const coverageTotal = Number(coverage.total || 0);
  const coverageCurrent = Number(coverage.current || 0);

  const levelChoices = [['all', '全部级别'], ['fix', '必须处理'], ['advise', '建议核对'], ['note', '提示']];
  const levelSelect = element('select', {class: 'health-filter-select', 'aria-label': '按级别筛选',
    change: event => setHealthFilter({level: event.target.value})},
  ...levelChoices.map(([value, label]) => element('option', {value, selected: (filter.level || 'all') === value},
    `${label}${value === 'all' ? '' : `（${byLevel[value] ?? 0}）`}`)));

  const kindSelect = element('select', {class: 'health-filter-select', 'aria-label': '按检查项筛选',
    change: event => setHealthFilter({kind: event.target.value})},
  element('option', {value: 'all', selected: (filter.kind || 'all') === 'all'}, '全部检查项'),
  ...kinds.map(check => element('option', {value: check.key, selected: filter.kind === check.key},
    `${check.name}（${check.count}）`)));

  const search = element('input', {class: 'health-filter-input', placeholder: '搜索结论关键词，回车应用',
    value: filter.q || '', maxlength: 60,
    keydown: event => { if (event.key === 'Enter') setHealthFilter({q: event.target.value}); },
    change: event => setHealthFilter({q: event.target.value})});
  const fromInput = element('input', {class: 'health-filter-input health-filter-number', type: 'number',
    min: 1, placeholder: '起始章', value: filter.from || '',
    change: event => setHealthFilter({from: event.target.value})});
  const toInput = element('input', {class: 'health-filter-input health-filter-number', type: 'number',
    min: 1, placeholder: '结束章', value: filter.to || '',
    change: event => setHealthFilter({to: event.target.value})});
  const unhandled = element('label', {class: 'health-filter-check'},
    element('input', {type: 'checkbox', checked: filter.unhandled !== false,
      change: event => setHealthFilter({unhandled: event.target.checked})}),
    '只看未处理');

  const selected = state.healthSelected || new Set();
  const pageSize = 2;
  const totalPages = Math.max(1, Math.ceil(rows.length / pageSize));
  const pageNo = Math.min(Math.max(1, Number(state.healthPage) || 1), totalPages);
  const pageRows = rows.slice((pageNo - 1) * pageSize, pageNo * pageSize);
  const list = pageRows.map(row => element('div', {class: `report-issue level-${row.level}`},
    element('div', {class: 'health-issue-head'},
      element('input', {type: 'checkbox', checked: selected.has(healthRowKey(row)),
        'aria-label': '选中这条结论',
        change: event => {
          if (event.target.checked) selected.add(healthRowKey(row));
          else selected.delete(healthRowKey(row));
        }}),
      pill(healthLevelNames[row.level] || row.level, row.level !== 'note'),
      row.chapter ? button(`第 ${row.chapter} 章`, () => healthJumpToChapter(row), 'secondary', !row.chapter_id) : null,
      row.chapter_id && healthFixableKinds.has(row.kind)
        ? button('AI 修复', () => healthRepair([row]), 'secondary', state.busy) : null,
      button(state.healthIgnored.has(healthRowKey(row)) ? '取消已处理' : '标记已处理',
        () => toggleHealthDone(row), 'secondary')),
    prose(`${row.chapter ? `第 ${row.chapter} 章 · ` : ''}${row.detail}`)));

  return stack(
    panel('全书体检 · 确定性检查', stack(
      element('div', {class: 'hero-meta'},
        pill(`章节 ${stats.chapters ?? 0} 章`), pill(`已写 ${stats.written ?? 0} 章`),
        pill(`总字 ${Number(stats.words || 0).toLocaleString()}`),
        pill(`中位 ${Number(stats.median || 0).toLocaleString()} 字`),
        stats.consistency_checked_at
          ? pill(`已并入一致性核对 ${String(stats.consistency_checked_at).slice(0, 16).replace('T', ' ')}`)
          : null,
        consistencyInfo.scope === 'book'
          ? pill(`全书一致性覆盖 ${coverageCurrent}/${coverageTotal} 章`, coverageStale > 0)
          : null,
        consistencyInfo.scope === 'book' && coverageStale > 0
          ? pill(`待复核 ${coverageStale} 章`, true)
          : null,
        pill(`对话占比 ${stats.dialogue ?? 0}%`),
        diff ? pill(`较上次 ${delta.words >= 0 ? '+' : ''}${Number(delta.words || 0).toLocaleString()} 字`,
          delta.words < 0) : null),
      element('div', {class: 'health-filter-bar'},
        levelSelect, kindSelect, search, fromInput, toInput, unhandled,
        button('重置筛选', () => setHealthFilter({level: 'all', kind: 'all', q: '', from: '', to: '', unhandled: true}),
          'secondary')),
      element('div', {class: 'hero-meta'},
        pill(`当前 ${rows.length} 条`), pill(`必须处理 ${byLevel.fix}`), pill(`建议 ${byLevel.advise}`),
        pill(`提示 ${byLevel.note}`), pill(`已处理 ${done}`, true), pill(`共 ${total} 条`)),
      diff ? element('div', {class: 'hero-meta'},
        pill(`新出现 ${diff.added_count} 条`, diff.added_count > 0),
        pill(`已解决 ${diff.resolved_count} 条`)) : null,
      rows.length ? stack(
        element('div', {class: 'health-bulk'},
          button('全选当前结果', () => {
            for (const row of rows.slice(0, 200)) selected.add(healthRowKey(row));
            render();
          }, 'secondary'),
          button('取消选择', () => { selected.clear(); render(); }, 'secondary'),
          button('AI 修复选中', () => healthRepair(
            (report.findings || []).filter(row => selected.has(healthRowKey(row)))), 'primary', state.busy),
          button('标记选中已处理', () => {
            for (const key of selected) state.healthIgnored.add(key);
            selected.clear();
            saveHealthIgnored();
            render();
          }, 'secondary'),
          button('取消选中已处理', () => {
            for (const key of selected) state.healthIgnored.delete(key);
            selected.clear();
            saveHealthIgnored();
            render();
          }, 'secondary')),
        element('div', {class: 'health-findings'}, ...list),
        localPaging(pageNo, totalPages, page => { state.healthPage = page; render(); }))
        : prose('当前筛选下没有结论。')),
      '确定性检查；「标记已处理」只记在本机，不修改作品。',
      element('div', {class: 'hero-meta'},
        button('保存快照并对比', saveHealthSnapshot, 'primary', state.busy),
        button('导出 Markdown', () => downloadHealthReport('md'), 'secondary', state.busy),
        button('导出 JSON', () => downloadHealthReport('json'), 'secondary', state.busy),
        button('全书一致性核对', startBookConsistency, 'primary', state.busy),
        button('重新体检', loadHealthReport, 'secondary', state.healthLoading || state.busy),
        button('刷新历史', loadHealthHistory, 'secondary', state.busy))),
    (state.healthSnapshots || []).length ? panel('历史快照', stack(
      ...(state.healthSnapshots || []).slice(0, 10).map(row => element('div', {class: 'health-snapshot-row'},
        element('strong', {}, row.created_at?.slice(0, 16).replace('T', ' ') || '未记录时间'),
        muted(`${row.written}/${row.chapters} 章 · ${Number(row.words || 0).toLocaleString()} 字 · ` +
          `必须 ${row.fix_count} / 建议 ${row.advise_count} / 提示 ${row.note_count}`))))) : null
  );
}
async function startBookConsistency() {
  if (!state.project || state.busy) return;
  setBusy('正在提交全书一致性核对…');
  try {
    const job = await post(`/writing/projects/${state.project.id}/consistency/book/tasks`, {});
    recordJob(job);
    notify('已提交全书一致性核对，完成后回到全书体检查看覆盖和问题。');
    void openProgress(job.id);
  } catch (error) {
    notify(`提交全书一致性核对失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

async function startFinalBookConsistency() {
  if (!state.project || state.busy) return;
  setBusy('正在提交最终全书核对…');
  try {
    const job = await post(`/writing/projects/${state.project.id}/consistency/book/final/tasks`, {});
    recordJob(job);
    notify('已提交最终全书核对（两轮采样），完成后回到全书一致性页查看结果。');
    void openProgress(job.id);
  } catch (error) {
    notify(`提交最终全书核对失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

async function loadBookConsistency() {
  const project = state.project;
  if (!project) return;
  const projectId = project.id;
  state.bookConsistencyLoading = true;
  state.bookConsistencyError = null;
  render();
  try {
    const [book, coverage, issues, canon, check, bookPlan] = await Promise.all([
      api(`/writing/projects/${projectId}/consistency/book`),
      api(`/writing/projects/${projectId}/consistency/coverage`),
      api(`/writing/projects/${projectId}/consistency/issues`, {filters: {limit: 60}}),
      api(`/writing/projects/${projectId}/canon/assertions`, {filters: {limit: 60}}),
      api(`/writing/projects/${projectId}/canon/check`),
      api(`/writing/projects/${projectId}/book-plan`),
    ]);
    if (!state.project || state.project.id !== projectId) return;
    state.bookConsistency = {book, coverage, issues, canon, check, bookPlan};
  } catch (error) {
    if (state.project?.id === projectId) state.bookConsistencyError = error.message;
  } finally {
    if (state.project?.id === projectId) {
      state.bookConsistencyLoading = false;
      render();
    }
  }
}

async function setBookIssueStatus(issue, status) {
  if (!state.project || state.busy || readOnlyProject()) return;
  let reason = '';
  if (status === 'waived') {
    reason = (window.prompt('请输入豁免原因（必须填写，会记录操作人和时间）') || '').trim();
    if (!reason) return;
  }
  setBusy('正在更新一致性问题状态…');
  try {
    await post(`/writing/projects/${state.project.id}/consistency/issues/${issue.id}/status`,
      reason ? {status, reason} : {status});
    notify('一致性问题状态已更新。');
    await loadBookConsistency();
  } catch (error) {
    notify(`更新问题状态失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

async function setCanonStatus(item, status) {
  if (!state.project || state.busy || readOnlyProject()) return;
  setBusy(status === 'established' ? '正在确认正典断言…' : '正在废弃正典断言…');
  try {
    await post(`/writing/canon/assertions/${item.id}/status`, {status});
    notify(status === 'established' ? '正典断言已确认。' : '正典断言已废弃。');
    await loadBookConsistency();
  } catch (error) {
    notify(`更新正典状态失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

function setBookPlanDialog() {
  if (!state.project || state.busy || readOnlyProject()) return;
  const plan = state.bookConsistency?.bookPlan;
  openAction({
    title: '全书完结约束',
    description: '每次保存创建新版本。终章必须包含必需短语，不能出现禁入短语；短语按原文逐字匹配。',
    submit: '保存新版本',
    fields: [
      {name: 'end_condition', label: '完结条件', type: 'textarea', rows: 3,
        value: plan?.end_condition || '', placeholder: '例如：终章完成旧案真相并归还信物，不再开启新约定。'},
      {name: 'required_end_phrases', label: '终章必需短语（每行一条）', type: 'textarea', rows: 3,
        value: (plan?.required_end_phrases || []).join('\n')},
      {name: 'forbidden_end_phrases', label: '终章禁入短语（每行一条）', type: 'textarea', rows: 3,
        value: (plan?.forbidden_end_phrases || []).join('\n')},
    ],
    send: data => {
      const split = text => String(text || '').split(/\r?\n/).map(item => item.trim()).filter(Boolean);
      return post(`/writing/projects/${state.project.id}/book-plan`, {
        end_condition: data.end_condition || '',
        required_end_phrases: split(data.required_end_phrases),
        forbidden_end_phrases: split(data.forbidden_end_phrases),
      });
    },
    success: () => '全书完结约束新版本已保存。',
    after: () => loadBookConsistency(),
  });
}

async function startCanonBackfill() {
  if (!state.project || state.busy || readOnlyProject()) return;
  setBusy('正在回填正典候选…');
  try {
    const job = await post(`/writing/projects/${state.project.id}/canon/extract/tasks`, {});
    recordJob(job);
    notify('已提交正典回填，完成后刷新本页查看候选断言。');
    void openProgress(job.id);
  } catch (error) {
    notify(`提交正典回填失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

function addCanonAssertionDialog() {
  openAction({
    title: '补记正典断言',
    description: '作者手工补记正典或作为 retcon 的新证据；有来源章节时引文必须逐字匹配正文。',
    submit: '保存断言',
    fields: [
      {name: 'entity_type', label: '实体类型', type: 'select', value: 'character',
        choices: [['character', '人物'], ['item', '物品'], ['place', '地点'], ['faction', '势力'],
          ['promise', '约定'], ['timeline', '时间线'], ['fact', '事实'], ['term', '术语']]
          .map(([value, label]) => ({value, label}))},
      {name: 'entity_key', label: '实体键（如人物 ID）', type: 'text', required: true, maxlength: 200},
      {name: 'entity_name', label: '展示名', type: 'text', maxlength: 200},
      {name: 'attribute', label: '属性', type: 'text', required: true, value: 'life_status', maxlength: 64},
      {name: 'value', label: '值', type: 'text', required: true, maxlength: 1000},
      {name: 'status', label: '状态', type: 'select', value: 'established',
        choices: [{value: 'established', label: '确认'}, {value: 'candidate', label: '候选'}]},
      {name: 'validity_kind', label: '有效性', type: 'select', value: 'fact',
        choices: [['fact', '客观事实'], ['belief', '角色认知'], ['rumor', '公开传闻'], ['plan', '计划']]
          .map(([value, label]) => ({value, label}))},
      {name: 'valid_from_chapter', label: '生效起始章号（可选）', type: 'number', min: 1},
      {name: 'source_chapter_id', label: '来源章节 ID（可选）', type: 'number', min: 1},
      {name: 'source_quote', label: '来源原文（有来源章节时必填）', type: 'textarea', rows: 2, maxlength: 4000},
    ],
    send: data => {
      const payload = {
        entity_type: data.entity_type, entity_key: data.entity_key.trim(),
        entity_name: data.entity_name.trim(), attribute: data.attribute.trim(), value: data.value,
        status: data.status, validity_kind: data.validity_kind, origin: 'manual',
        valid_from_chapter: data.valid_from_chapter ? Number(data.valid_from_chapter) : null,
        source_chapter_id: data.source_chapter_id ? Number(data.source_chapter_id) : null,
        source_quote: data.source_quote || '',
      };
      if (!payload.entity_key || !payload.attribute || !payload.value) throw new Error('请填写实体键、属性和值');
      return post(`/writing/projects/${state.project.id}/canon/assertions`, payload);
    },
    success: () => '正典断言已保存。',
    after: () => loadBookConsistency(),
  });
}

function bookCoveragePill(chapter) {
  const name = chapter.state === 'current' ? '当前'
    : chapter.state === 'stale' ? '待复核' : '未纳入';
  return element('span', {class: 'pill' + (chapter.state === 'current' ? '' : ' warm'),
    title: chapter.stale_reason || ''}, `第 ${chapter.chapter_number} 章 ${name}`);
}

function bookConsistencyView() {
  if (state.bookConsistencyLoading && !state.bookConsistency) {
    return panel('全书一致性', muted('正在读取书级基线、覆盖矩阵、问题与正典状态…'));
  }
  if (state.bookConsistencyError && !state.bookConsistency) {
    return panel('全书一致性', stack(
      muted(`读取失败：${state.bookConsistencyError}`),
      actions(button('重试', loadBookConsistency, 'primary', state.bookConsistencyLoading))));
  }
  const data = state.bookConsistency;
  if (!data) {
    return panel('全书一致性', stack(
      muted('还没有书级一致性数据。先运行全书核对，再查看覆盖矩阵、问题生命周期与正典状态。'),
      actions(button('读取', loadBookConsistency, 'primary', state.bookConsistencyLoading))));
  }
  const {book, coverage, issues, canon, check, bookPlan} = data;
  const summary = coverage.coverage || book.coverage || {};
  const baseline = book.baseline || {};
  const completion = book.completion || {};
  const issueItems = issues.items || [];
  const canonItems = canon.items || [];
  const blockers = completion.blockers || [];
  const issuePageSize = 6;
  const issuePage = Math.max(1, Math.min(Number(state.bookConsistencyIssuePage) || 1,
    Math.max(1, Math.ceil(issueItems.length / issuePageSize))));
  const issueRows = issueItems.slice((issuePage - 1) * issuePageSize, issuePage * issuePageSize);
  const issueTotalPages = Math.max(1, Math.ceil(issueItems.length / issuePageSize));

  const top = panel('全书一致性', stack(
    actions(
      button('全书核对', startBookConsistency, 'primary', state.busy || readOnlyProject()),
      button('最终核对', startFinalBookConsistency, 'secondary', state.busy || readOnlyProject()),
      button('完结约束', setBookPlanDialog, 'secondary', state.busy || readOnlyProject()),
      button('刷新', loadBookConsistency, 'secondary', state.bookConsistencyLoading)),
    element('div', {class: 'hero-meta'},
      pill(`书级基线 ${baseline.checked_at ? new Date(baseline.checked_at).toLocaleString() : '无'}`),
      pill(`覆盖 ${summary.current || 0}/${summary.total || 0}`, Number(summary.stale || 0) > 0 || Number(summary.never || 0) > 0),
      pill(`待复核 ${summary.stale || 0}`, Number(summary.stale || 0) > 0),
      pill(`未纳入 ${summary.never || 0}`, Number(summary.never || 0) > 0),
      pill(`问题 ${issues.total || 0}`),
      pill(`正典 ${check.assertion_count || 0}`),
      pill(bookPlan ? `蓝图 v${bookPlan.version_no}` : '未设完结约束', !bookPlan),
      pill(completion.ready ? '可完本' : `阻断 ${blockers.length} 项`, !completion.ready)),
    bookPlan ? muted(`完结条件：${bookPlan.end_condition || '未填写'}`) : muted('尚未设置全书完结约束。'),
    completion.ready ? muted('当前书级基线与生命周期满足完本门禁。')
      : muted(`完本阻断：${blockers.join('；')}`),
    state.bookConsistencyError ? muted(`刷新失败：${state.bookConsistencyError}`) : null),
    '书级覆盖、问题生命周期与正典状态');

  const matrix = panel('覆盖矩阵', stack(
    ...(coverage.volumes || []).map(volume => element('div', {class: 'report-issue'},
      element('div', {class: 'health-issue-head'},
        element('strong', {}, `${volume.volume_number ? `第 ${volume.volume_number} 卷` : '未分卷'} ${volume.title || ''}`),
        pill(`${(volume.chapters || []).length} 章`)),
      element('div', {class: 'hero-meta'}, ...(volume.chapters || []).map(bookCoveragePill)))),
    !(coverage.volumes || []).length ? muted('还没有可展示的章节覆盖。') : null),
    'current / stale / never 由当前正文与最近书级 baseline 计算');

  const canonPanel = panel('正典断言', stack(
    readOnlyProject() ? null : actions(
      button('回填正典', startCanonBackfill, 'secondary', state.busy),
      button('补记正典', addCanonAssertionDialog, 'secondary', state.busy)),
    ...canonItems.slice(0, 12).map(item => element('div', {class: 'report-issue'},
      element('div', {class: 'health-issue-head'},
        pill(item.entity_name || item.entity_key), pill(item.attribute), pill(item.status),
        item.validity_kind && item.validity_kind !== 'fact' ? pill(item.validity_kind, true) : null),
      muted(`${item.entity_type} · ${String(item.value || '').slice(0, 220)}`),
      readOnlyProject() ? null : actions(
        item.status === 'candidate' ? button('确认', () => setCanonStatus(item, 'established'), 'secondary', state.busy) : null,
        ['candidate', 'established'].includes(item.status)
          ? button('废弃', () => setCanonStatus(item, 'superseded'), 'secondary', state.busy) : null))),
    check.findings?.length ? muted(`L0 规则问题：${check.findings.map(row => row.title).join('；')}`)
      : muted(check.initialized ? 'L0 确定性规则未发现问题。' : '正典账本尚未初始化，确定性规则暂不可用。'),
    canonItems.length > 12 ? muted(`仅显示前 12 条；共 ${canon.items?.length ?? canonItems.length} 条。`) : null),
    '候选断言需确认后才作为客观正典；可用“补记正典/废弃”手工覆盖，原子 retcon 与影响范围预览后续补充');

  const issuesPanel = panel(`一致性问题（${issueItems.length} / ${issues.total || 0}）`, stack(
    ...issueRows.map(issue => element('div', {class: 'report-issue'},
      element('div', {class: 'health-issue-head'},
        pill(issue.severity === 'major' ? '必须处理' : '建议核对', issue.severity === 'major'),
        pill(issue.effective_status || issue.status),
        pill(issue.category || 'other'),
        element('strong', {}, issue.title || '未命名问题')),
      prose(String(issue.issue?.explanation || issue.issue?.suggestion || '').slice(0, 360)),
      issue.issue?.evidence?.length
        ? element('blockquote', {class: 'prose consistency-quote'}, issue.issue.evidence[0].quote || '') : null,
      readOnlyProject() ? null : actions(
        ['open', 'accepted', 'fixing', 'stale'].includes(issue.status)
          ? button('接受', () => setBookIssueStatus(issue, 'accepted'), 'secondary', state.busy) : null,
        ['resolved', 'waived'].includes(issue.status)
          ? button('重新打开', () => setBookIssueStatus(issue, 'open'), 'secondary', state.busy)
          : button('标记已修复', () => setBookIssueStatus(issue, 'resolved'), 'secondary', state.busy),
        ['resolved', 'waived'].includes(issue.status) ? null
          : button('豁免', () => setBookIssueStatus(issue, 'waived'), 'secondary', state.busy)))),
    !issueItems.length ? muted('当前没有问题记录。') : null,
    issueItems.length > issuePageSize
      ? localPaging(issuePage, issueTotalPages, page => { state.bookConsistencyIssuePage = page; render(); })
      : null),
    '问题按指纹去重，保留 open/accepted/fixing/resolved/waived/stale；豁免需要原因');

  return stack(top, element('div', {class: 'layout'}, matrix, canonPanel), issuesPanel);
}

async function saveHealthSnapshot() {
  if (!state.project || state.busy) return;
  setBusy('正在保存体检快照…');
  try {
    const data = await api(`/writing/projects/${state.project.id}/health/snapshots`, {method: 'POST'});
    state.healthReport = data.report;
    state.healthDiff = data.diff;
    await loadHealthHistory();
    notify(`快照已保存（#${data.snapshot_id}）：新出现 ${data.diff.added_count} 条、已解决 ${data.diff.resolved_count} 条。`);
  } catch (error) {
    notify(`保存快照失败：${error.message}`, 'error');
  } finally {
    setBusy();
    render();
  }
}

async function loadHealthHistory() {
  if (!state.project) return;
  try {
    const data = await api(`/writing/projects/${state.project.id}/health/snapshots`);
    state.healthSnapshots = data.items || [];
  } catch (error) {
    state.healthSnapshots = [];
  }
}

async function downloadHealthReport(format = 'md') {
  if (!state.project) return;
  const response = await authenticatedFetch(
    `${API_BASE_URL}/writing/projects/${state.project.id}/health/export?format=${format}`);
  if (!response.ok) {
    notify('导出失败，请重试。', 'error');
    return;
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = element('a', {href: url, download: `${state.project.title || '作品'}-体检报告.${format}`});
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
  notify(`已导出 ${format === 'json' ? 'JSON' : 'Markdown'} 报告。`);
}

const readerScoreLabels = {comprehension: '能看懂', opening: '开篇吸引', retention: '追读意愿',
  payoff: '情绪回报', freshness: '新鲜感'};
const readerAreaLabels = {comprehension: '理解', continuity: '连续性', character: '角色', world: '设定',
  plot: '剧情', pacing: '节奏', market: '市场', emotion: '情绪'};

function readerScorePills(scores) {
  const data = scores || {};
  return Object.entries(readerScoreLabels).map(([key, label]) =>
    pill(`${label} ${Number(data[key] ?? 0)}`));
}

function readerIssueCard(issue, showRoles = false) {
  return element('div', {class: 'report-issue'},
    element('div', {class: 'health-issue-head'},
      pill(issue.severity || 'P2', issue.severity === 'P0'),
      pill(readerAreaLabels[issue.area] || issue.area || '问题'),
      issue.chapter_number ? pill(`第 ${issue.chapter_number} 章`) : null,
      showRoles && (issue.supporting_roles || []).length
        ? pill(issue.supporting_roles.join(' / ')) : null),
    prose(issue.problem || issue.reader_impact || ''),
    issue.evidence ? muted(`证据：${issue.evidence}`) : null,
    issue.suggestion ? prose(`建议：${issue.suggestion}`) : null);
}

function readerSummaryView(report) {
  const summary = report.summary || {};
  const strengths = summary.top_strengths || [];
  const actions = summary.priority_actions || [];
  const disagreements = summary.reader_disagreements || [];
  return stack(
    panel('评审总览', stack(
      element('div', {class: 'hero-meta'}, ...readerScorePills(report.average_scores)),
      prose(summary.overall_verdict || '读者评审已完成。'),
      (report.failed_readers || []).length
        ? muted(`未完成评审：${report.failed_readers.map(row => row.reader_name || row.reader_id).join('、')}`)
        : null,
      ...(summary.top_issues || []).map(issue => readerIssueCard(issue, true)),
      strengths.length ? details(['最值得保留的优点', strengths.join('；')]) : null,
      actions.length ? details(['如果只改几件事', actions.join('；')]) : null,
      disagreements.length ? details(['读者分歧', disagreements.join('；')]) : null)),
    '评审只给建议，不修改正文。每条问题进入读者详情后可核对原文引文。');
}

function readerDetailView(row) {
  const review = row.review || {};
  const issues = review.issues || [];
  const drops = review.drop_off_points || [];
  const suggestions = review.top_suggestions || [];
  return panel(`读者意见 · ${row.reader_name || row.reader_id}`,
    stack(
      element('div', {class: 'hero-meta'},
        pill(review.can_follow ? '能跟上主线' : '主线不清楚', !review.can_follow),
        ...readerScorePills(review.scores)),
      prose(review.verdict || ''),
      review.strongest_hook ? details(['最强钩子', review.strongest_hook]) : null,
      drops.length ? stack(
        element('h3', {class: 'reader-subhead'}, '弃读点'),
        ...drops.map(row => element('div', {class: 'report-issue'},
          element('div', {class: 'health-issue-head'}, pill(`第 ${row.chapter_number || '?'} 章`)),
          prose(row.reason || ''), muted(`证据：${row.evidence || ''}`)))) : null,
      issues.length ? stack(
        element('h3', {class: 'reader-subhead'}, '问题'),
        ...issues.map(issue => readerIssueCard({
          severity: issue.severity, area: issue.area, chapter_number: issue.chapter_number,
          problem: issue.reader_impact, evidence: issue.quote, suggestion: issue.suggestion,
        }))) : muted('没有额外问题。'),
      suggestions.length ? details(['具体建议', suggestions.join('；')]) : null),
    '这是该读者独立阅读后给出的意见。');
}

async function loadReaderPanel() {
  if (!state.project || state.readerLoading) return;
  const projectId = state.project.id;
  state.readerLoading = true;
  state.readerError = null;
  render();
  try {
    const data = await api(`/writing/projects/${projectId}/reader-panel`);
    if (!state.project || state.project.id !== projectId) return;
    state.readerReport = data.report || null;
    state.readerCheckedAt = data.checked_at || null;
    state.readerPage = 1;
  } catch (error) {
    if (state.project?.id === projectId) state.readerError = error.message;
  } finally {
    state.readerLoading = false;
    if (state.project?.id === projectId) render();
  }
}

async function pollReaderPanel(jobId, projectId) {
  for (let attempt = 0; attempt < 180; attempt += 1) {
    await new Promise(resolve => setTimeout(resolve, 4000));
    if (!state.project || state.project.id !== projectId) return;
    try {
      const job = await api(`/generation-jobs/${jobId}`);
      if (job.status === 'completed') {
        state.readerJobId = null;
        notify('读者评审团已完成。');
        await loadReaderPanel();
        return;
      }
      if (job.status === 'failed') {
        state.readerJobId = null;
        notify(`读者评审团失败：${job.error?.message || job.message || '生成失败'}`, 'error');
        render();
        return;
      }
    } catch (error) {
      state.readerJobId = null;
      render();
      return;
    }
  }
  state.readerJobId = null;
  render();
}

async function startReaderPanel(limit) {
  if (!state.project || state.readerSubmitting || state.readerJobId || readOnlyProject()) return;
  const projectId = state.project.id;
  state.readerSubmitting = true;
  render();
  try {
    const job = await post(`/writing/projects/${projectId}/reader-panel/tasks`,
      {chapter_limit: limit});
    recordJob(job);
    state.readerJobId = job.id;
    notify(`读者评审团已开始，正在独立阅读前 ${limit} 章。`);
    void pollReaderPanel(job.id, projectId);
  } catch (error) {
    notify(`读者评审团提交失败：${error.message}`, 'error');
  } finally {
    state.readerSubmitting = false;
    render();
  }
}

function readerPanelView() {
  const report = state.readerReport;
  const busy = state.readerLoading || state.readerSubmitting || Boolean(state.readerJobId)
    || state.busy || readOnlyProject();
  const bar = element('div', {class: 'hero-meta'},
    button('评审前三章', () => void startReaderPanel(3), 'primary', busy),
    button('评审前五章', () => void startReaderPanel(5), 'secondary', busy),
    button('刷新报告', loadReaderPanel, 'secondary', state.readerLoading || state.busy),
    state.readerJobId ? pill('评审中', true) : null);
  if (state.readerLoading && !report) {
    return panel('读者评审团', stack(muted('正在读取最近一次评审报告…'), bar));
  }
  if (state.readerError && !report) {
    return panel('读者评审团', stack(prose(`报告读取失败：${state.readerError}`), bar));
  }
  if (!report) {
    return panel('读者评审团', stack(
      muted('还没有读者评审报告。评审只读小说正文和角色适合看到的设定，不修改正文。'),
      bar,
      muted('默认会评审当前作品已有的前三章或前五章；没有正文的章节不会被选中。')));
  }
  const readers = report.readers || [];
  const totalPages = Math.max(1, readers.length + 1);
  const pageNo = Math.min(Math.max(1, Number(state.readerPage) || 1), totalPages);
  const range = (report.chapter_numbers || []).length
    ? `第 ${report.chapter_numbers[0]}—${report.chapter_numbers[report.chapter_numbers.length - 1]} 章` : '未记录范围';
  const pages = [
    element('div', {class: 'hero-meta'},
      pill(`评审范围：${range}`), pill(`读者 ${readers.length} 位`),
      report.failed_readers?.length ? pill(`失败 ${report.failed_readers.length} 位`, true) : null,
      report.generated_at ? pill(`生成于 ${String(report.generated_at).slice(0, 16).replace('T', ' ')}`) : null),
    localPaging(pageNo, totalPages, page => { state.readerPage = page; render(); }),
  ].filter(Boolean);
  const content = pageNo === 1 ? readerSummaryView(report) : readerDetailView(readers[pageNo - 2]);
  return stack(
    panel('读者评审团', stack(bar, ...pages)),
    content,
    pageNo === 1 ? null : localPaging(pageNo, totalPages, page => { state.readerPage = page; render(); }));
}

async function loadHealthReport() {
  if (!state.project || state.healthLoading) return;
  state.healthLoading = true;
  state.healthIgnored = loadHealthIgnored();
  render();
  try {
    const report = await api(`/writing/projects/${state.project.id}/health`);
    state.healthReport = report;
    void loadHealthHistory();
  } catch (error) {
    notify(`全书体检失败：${error.message}`, 'error');
  } finally {
    state.healthLoading = false;
    render();
  }
}

const action = $('action-dialog');
let task = null;
const noteField = {name: 'instruction', label: '补充要求（可选）', type: 'textarea', maxlength: 2000,
  placeholder: '例如：加强主角与世界规则的冲突'};
const volumeThemeField = {name: 'volume_theme', label: '本卷大纲主题', type: 'textarea', required: true,
  maxlength: 500, rows: 3, placeholder: '例如：主角第一次进入旧港地下拍卖会，夺回线索却暴露身份'};
const plotProgressionField = {name: 'plot_progression', label: '剧情进展规划', type: 'textarea', required: true,
  maxlength: 4000, rows: 4, placeholder: '例如：前半卷追查旧票，中段进入拍卖会，卷末夺回线索但暴露身份；每阶段写明目标、阻碍和结果'};
const numberField = (name, label, value, min, max) => ({name, label, value, min, max, type: 'number', required: true});
function modelProfile(modelId) {
  const wanted = String(modelId || state.modelChoice || state.modelSystemDefault || '').trim();
  return (state.modelOptions || []).find(item => item.id === wanted) || null;
}

function modelSupportsThinking(modelId) {
  return Boolean(modelProfile(modelId)?.thinking);
}

function requestThinking(modelId) {
  return Boolean(state.thinking) && modelSupportsThinking(modelId);
}

const modelChoices = () => state.modelOptions.length
  ? [{value: '', label: '系统默认', thinking: modelSupportsThinking(state.modelSystemDefault),
      detail: state.modelOptions.find(item => item.id === state.modelSystemDefault)?.model || '跟随系统主模型'},
    ...state.modelOptions.map(item => ({value: item.id, label: item.model, detail: item.label,
      thinking: Boolean(item.thinking)}))]
  : [];

const knowledgeCategoryLabels = {worldbuilding: '世界观构造', outline: '大纲', prose: '正文'};

function closeActionThen(callback) {
  const dialog = $('action-dialog');
  if (dialog.open) dialog.close();
  callback();
}

function openAction(options) {
  if (state.busy) return;
  task = options;
  action.classList.remove('stage-detail-dialog');
  $('cancel-action').hidden = false;
  $('action-title').textContent = options.title;
  $('action-description').textContent = options.description;
  $('action-error').hidden = true;
  $('action-submit').textContent = options.submit;
  $('action-fields').replaceChildren(...options.fields.map(({label, type, value, choices, change, ...attributes}, index) => {
    if (type === 'checkbox') {
      // 复选框：值从 FormData 的「有没有这个键」判断，勾选态用 checked。
      const box = element('input', {...attributes, type: 'checkbox', checked: Boolean(value)});
      if (index === 0) box.autofocus = true;
      return element('label', {class: 'control control-checkbox'}, box, label);
    }
    const input = type === 'select' ? element('select', {...attributes, change}, choices.map(choice =>
      element('option', {value: choice.value}, choice.label))) :
      type === 'textarea' ? element('textarea', attributes) : element('input', {...attributes, type});
    input.value = value ?? '';
    if (index === 0) input.autofocus = true;
    return element('label', {class: 'control'}, label, input);
  }));
  if (options.extra) $('action-fields').append(options.extra);
  action.classList.toggle('detail-dialog', Boolean(options.wide));
  action.classList.toggle('dialog-head-left', Boolean(options.leftHeader));
  action.showModal();
}

function setActionBusy(busy) {
  for (const control of $('action-form').elements) control.disabled = busy;
  $('action-submit').textContent = busy ? (task?.pending || '正在生成…') : (task?.submit || '继续');
}

function closeAction() { if (!state.busy) action.close(); }
$('close-action').onclick = closeAction;
$('cancel-action').onclick = closeAction;
action.addEventListener('cancel', (event) => { if (state.busy) event.preventDefault(); });

$('action-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (state.busy || !task) return;
  const requestingAccount = account;
  const submitted = task;
  const form = new FormData(event.currentTarget);
  const data = Object.fromEntries(form);
  for (const field of submitted.fields) {
    if (field.type === 'checkbox') data[field.name] = form.has(field.name);
    else if (field.type === 'number') data[field.name] = Number(data[field.name]);
    else if (field.name !== 'content') data[field.name] = String(data[field.name] ?? '').trim();
  }
  $('action-error').hidden = true;
  setBusy(submitted.taskPath ? '正在提交后台任务…' : (submitted.pending || '正在保存…'));
  setActionBusy(true);
  try {
    let receipt;
    try {
      const payload = submitted.payload ? submitted.payload(data, form) : data;
      let requestPayload = submitted.useModel && state.modelChoice ? {...payload, model: state.modelChoice} : payload;
      // 深度思考开关总是显式下发：开=请求模型输出思考过程，关=要求不要输出。
      if (isGenerationPath(submitted.taskPath || '')) {
        requestPayload = {...requestPayload, thinking: requestThinking(requestPayload.model)};
      }
      if (submitted.taskPath) {
        // 记下这次请求，进度页「没有思考内容」时可以用同样参数重试。
        state.lastTask = {path: submitted.taskPath, payload: requestPayload};
      }
      receipt = submitted.taskPath ? await post(submitted.taskPath, requestPayload) : await submitted.send(requestPayload);
      if (account !== requestingAccount) return;
    }
    catch (error) {
      if (account !== requestingAccount) return;
      $('action-error').textContent = error instanceof TypeError ? '连接中断。若操作会写入数据，请刷新项目核对结果后再试。' : error.message;
      $('action-error').hidden = false;
      return;
    }
    action.close();
    if (submitted.taskPath) {
      recordJob(receipt);
      return;
    }
    notify(submitted.success(receipt));
    if (submitted.after) {
      try { await submitted.after(receipt); }
      catch (error) { notify(`操作已完成，但刷新结果失败：${error.message}。请刷新书架。`, 'error'); }
    }
  } finally {
    if (account === requestingAccount) {
      setActionBusy(false);
      setBusy();
      render();
    }
  }
});

// 规划下一卷：台账 → 方向候选（可自定义/重生成）→ 阶段骨架 → 简报 → 现有大纲任务。
function outlinePlanRange() {
  const totalWords = Number(state.project?.target_word_count) || 0;
  const min = totalWords ? Math.max(1000, Math.round(totalWords * 0.15)) : 20000;
  const max = totalWords ? Math.max(min, Math.round(totalWords * 0.20)) : 30000;
  const volumeNumber = Math.max(0, ...(state.volumes || []).map(row => Number(row.volume_number) || 0)) + 1;
  return {min, max, volumeNumber};
}

function outlinePlanLedgerPanel(plan) {
  const ledger = plan.ledger || {};
  const previous = ledger.previous_volume;
  const open = (ledger.open_items || []).slice(0, 6).map(item => item.title).filter(Boolean).join('、');
  return panel('本卷已知条件', stack(
    previous ? prose(`上一卷《${previous.title || ''}》：${previous.summary || '暂无摘要'}`) : muted('还没有上一卷大纲，本次按开卷规划处理。'),
    ledger.ending_hook ? prose(`上一卷结尾：${ledger.ending_hook}`) : null,
    open ? prose(`未回收伏笔：${open}`) : null,
    ledger.rhythm ? muted(`节奏画像：${ledger.rhythm.chapters} 章 / ${ledger.rhythm.words} 字`) : null,
    (ledger.character_states || []).length ? muted(`已建档角色 ${ledger.character_states.length} 位`) : null,
    plan.snapshot ? muted('本卷上一次规划已保存台账快照；本次以实时台账为准。') : null));
}

function outlinePlanCandidatesExtra(plan) {
  return stack(outlinePlanLedgerPanel(plan),
    ...(plan.candidates || []).map(candidate => element('section', {class: 'outline-plan-card'},
      element('div', {class: 'hero-meta'}, pill(candidate.function), pill(candidate.id)),
      element('strong', {}, candidate.headline),
      prose(candidate.main_conflict),
      (candidate.basis || []).length
        ? muted(candidate.basis.map(item => `${item.dimension}：${item.detail}`).join('；')) : null,
      candidate.risk ? muted(`风险：${candidate.risk}`) : null)),
    actions(button('按补充重新生成候选', regenerateOutlineDirections, 'secondary')));
}

function outlineDirectionDialog() {
  const plan = outlinePlanDraft;
  if (!plan) return;
  const candidates = plan.candidates || [];
  const options = candidates.map(item => ({value: item.id, label: `${item.function}｜${item.headline}`.slice(0, 120)}));
  options.push({value: 'custom', label: '自定义方向（写在下方）'});
  openAction({
    title: `规划第 ${plan.volumeNumber} 卷 · 方向`,
    description: '依据上一卷台账、类型、文风与世界观给出候选；选一个，或写下你的方向让 AI 整理。',
    submit: '采用并生成骨架',
    wide: true,
    fields: [
      {name: 'direction_id', label: '候选方向', type: 'select', value: options[0]?.value || 'custom', choices: options},
      {name: 'target_word_min', label: '本卷字数下限', type: 'number', value: plan.min, min: 1000, max: 10000000},
      {name: 'target_word_max', label: '本卷字数上限', type: 'number', value: plan.max, min: 1000, max: 10000000},
      {name: 'custom_text', label: '自定义补充（选「自定义方向」时生效）', type: 'textarea', maxlength: 3000, rows: 3,
        placeholder: '例如：我想让主角这次先输一次，代价是失去一个盟友'},
    ],
    extra: outlinePlanCandidatesExtra(plan),
    send: async data => {
      plan.min = Number(data.target_word_min) || plan.min;
      plan.max = Number(data.target_word_max) || plan.max;
      const base = {volume_number: plan.volumeNumber, target_word_min: plan.min, target_word_max: plan.max,
        ...(state.modelChoice ? {model: state.modelChoice} : {})};
      if (data.direction_id === 'custom') {
        if (!data.custom_text.trim()) throw new Error('请选择候选方向，或写下你的方向');
        await startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/directions/adopt/tasks`,
          {...base, custom_text: data.custom_text.trim()}, '自定义方向整理');
        return {};
      }
      const direction = candidates.find(item => item.id === data.direction_id) || candidates[0];
      plan.direction = direction;
      await startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/skeleton/tasks`,
        {...base, direction}, '骨架生成');
      return {};
    },
    success: () => ' ',
    after: () => {},
  });
}

async function regenerateOutlineDirections() {
  const plan = outlinePlanDraft;
  if (!plan) return;
  const custom = document.querySelector('#action-fields [name=custom_text]')?.value || '';
  const min = Number(document.querySelector('#action-fields [name=target_word_min]')?.value) || plan.min;
  const max = Number(document.querySelector('#action-fields [name=target_word_max]')?.value) || plan.max;
  action.close();
  setBusy('正在提交方向重生成任务…');
  try {
    const job = await post(`/writing/projects/${plan.projectId}/outline-plan/directions/regenerate/tasks`, {
      volume_number: plan.volumeNumber, target_word_min: min, target_word_max: max,
      custom_text: custom, rejected: (plan.candidates || []).map(item => item.headline),
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    recordJob(job);
    plan.min = min;
    plan.max = max;
    await openProgress(job.id);
  } catch (error) {
    notify(`方向重生成提交失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function outlineSkeletonDialog() {
  const plan = outlinePlanDraft;
  if (!plan?.skeleton) return;
  const skeleton = plan.skeleton;
  const stages = skeleton.stages || [];
  const isFirstVolume = plan.volumeNumber === 1;
  const fields = [
    ...(isFirstVolume ? [{name: 'opening_strategy', label: '本卷开篇策略（第 1—3 章）', type: 'textarea',
      value: skeleton.opening_strategy || '', maxlength: 300, rows: 2,
      placeholder: '例如：事件开场 / 悬念开场 / 日常切入'}] : []),
    {name: 'theme', label: '本卷主题', type: 'textarea', value: skeleton.theme || '', maxlength: 500, rows: 2},
    ...stages.flatMap(stage => [
      {name: `stage_${stage.index}_goal`, label: `阶段 ${stage.index} · 目标`, type: 'textarea',
        value: stage.goal || '', maxlength: 1000, rows: 2},
      {name: `stage_${stage.index}_obstacle`, label: `阶段 ${stage.index} · 阻力`, type: 'textarea',
        value: stage.obstacle || '', maxlength: 1000, rows: 2},
      {name: `stage_${stage.index}_result`, label: `阶段 ${stage.index} · 结果`, type: 'textarea',
        value: stage.result || '', maxlength: 1000, rows: 2},
    ]),
    {name: 'ending_state', label: '卷末状态', type: 'textarea', value: skeleton.ending_state || '', maxlength: 1000, rows: 2},
    {name: 'feedback', label: '重新生成要求（可选，配合下方按钮）', type: 'textarea', maxlength: 1000, rows: 2},
  ];
  const collect = data => ({
    ...skeleton,
    theme: data.theme || skeleton.theme,
    opening_strategy: isFirstVolume ? (data.opening_strategy || skeleton.opening_strategy || '')
      : (skeleton.opening_strategy || ''),
    ending_state: data.ending_state || skeleton.ending_state,
    stages: stages.map(stage => ({
      ...stage,
      goal: data[`stage_${stage.index}_goal`] || stage.goal,
      obstacle: data[`stage_${stage.index}_obstacle`] || stage.obstacle,
      result: data[`stage_${stage.index}_result`] || stage.result,
    })),
  });
  openAction({
    title: `规划第 ${plan.volumeNumber} 卷 · 骨架`,
    description: '确认或修改每个阶段的目标、阻力与结果；提交后确认本卷需要的角色与势力。',
    submit: '确认骨架',
    wide: true,
    fields,
    extra: stack(
      ...stages.map(stage => muted(`阶段 ${stage.index}：需兑现 ${(stage.payoff || []).join('、') || '无'}；钩子 ${stage.hook || '无'}`)),
      actions(button('按补充要求重新生成骨架', regenerateOutlineSkeleton, 'secondary'))),
    send: async data => {
      const edited = collect(data);
      plan.skeleton = edited;
      const model = state.modelChoice ? {model: state.modelChoice} : {};
      await startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/requirements/tasks`, {
        volume_number: plan.volumeNumber, target_word_min: plan.min, target_word_max: plan.max,
        direction: plan.direction, skeleton: edited, ...model,
      }, '需求单生成');
      return {};
    },
    success: () => ' ',
    after: () => {},
  });
}

async function regenerateOutlineSkeleton() {
  const plan = outlinePlanDraft;
  if (!plan?.direction) return;
  const feedback = document.querySelector('#action-fields [name=feedback]')?.value || '';
  action.close();
  setBusy('正在提交骨架重生成任务…');
  try {
    const job = await post(`/writing/projects/${plan.projectId}/outline-plan/skeleton/tasks`, {
      volume_number: plan.volumeNumber, direction: plan.direction, custom_text: feedback,
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    recordJob(job);
    await openProgress(job.id);
  } catch (error) {
    notify(`骨架重生成提交失败：${error.message}`, 'error');
  } finally {
    setBusy();
  }
}

function outlinePlanPrecastPanel(rows) {
  if (!rows?.length) return null;
  return panel('已预生成的角色', stack(
    ...rows.map(row => prose(`${row.name || '未命名'}（${row.role || '角色'}）`)),
    muted('大纲生成后会自动接入本卷戏份；阶段档案可稍后生成。')));
}

function outlinePlanRequirementsPanel(requirements) {
  const characters = requirements?.characters || [];
  const factions = requirements?.factions || [];
  if (!characters.length && !factions.length) return muted('本卷没有额外的角色或势力需求。');
  const stages = slot => (slot.stages || []).length ? `；阶段 ${slot.stages.join('、')}` : '';
  return panel('本卷角色与势力需求', stack(
    ...characters.map(slot => prose(`角色：${slot.count} 位${slot.slot} —— ${slot.function}` +
      (slot.faction ? `（${slot.faction}）` : '') + stages(slot))),
    ...factions.map(item => prose(`势力：${item.mode === 'reuse' ? '复用' : '新建'} ${item.name}` +
      (item.goal ? ` —— ${item.goal}` : '')))));
}

function requirementStageText(stages) {
  return (stages || []).join(',');
}

function parseRequirementStages(text) {
  return String(text || '').split(/[,，、\s]+/).map(value => Number(value))
    .filter(value => Number.isInteger(value) && value > 0).slice(0, 6);
}

function requirementFields(requirements) {
  const slots = requirements.characters || [];
  const factions = requirements.factions || [];
  return [
    ...slots.flatMap((slot, index) => [
      {name: `cast_${index}_slot`, label: `角色 ${index + 1} · 职能（清空即删除）`, value: slot.slot || '', maxlength: 40},
      {name: `cast_${index}_count`, label: `角色 ${index + 1} · 人数`, type: 'number', value: slot.count || 1, min: 1, max: 4},
      {name: `cast_${index}_function`, label: `角色 ${index + 1} · 作用`, value: slot.function || '', maxlength: 300},
      {name: `cast_${index}_faction`, label: `角色 ${index + 1} · 归属势力（可空）`, value: slot.faction || '', maxlength: 160},
      {name: `cast_${index}_stages`, label: `角色 ${index + 1} · 出场阶段（逗号分隔）`, value: requirementStageText(slot.stages)},
    ]),
    {name: 'cast_new_slot', label: '新增角色 · 职能（可空）', value: '', maxlength: 40},
    {name: 'cast_new_count', label: '新增角色 · 人数', type: 'number', value: 1, min: 1, max: 4},
    {name: 'cast_new_function', label: '新增角色 · 作用', value: '', maxlength: 300},
    {name: 'cast_new_faction', label: '新增角色 · 归属势力（可空）', value: '', maxlength: 160},
    {name: 'cast_new_stages', label: '新增角色 · 出场阶段（逗号分隔）', value: ''},
    ...factions.flatMap((item, index) => [
      {name: `faction_${index}_mode`, label: `势力 ${index + 1} · 方式`, type: 'select', value: item.mode || 'new',
        choices: [{value: 'new', label: '新建'}, {value: 'reuse', label: '复用'}]},
      {name: `faction_${index}_name`, label: `势力 ${index + 1} · 名称`, value: item.name || '', maxlength: 160},
      {name: `faction_${index}_goal`, label: `势力 ${index + 1} · 目标`, value: item.goal || '', maxlength: 500},
    ]),
    {name: 'faction_new_mode', label: '新增势力 · 方式', type: 'select', value: 'new',
      choices: [{value: 'new', label: '新建'}, {value: 'reuse', label: '复用'}]},
    {name: 'faction_new_name', label: '新增势力 · 名称（可空）', value: '', maxlength: 160},
    {name: 'faction_new_goal', label: '新增势力 · 目标', value: '', maxlength: 500},
    {name: 'precast', type: 'checkbox', value: true, label: '先生成本卷角色再写大纲（推荐，需要多等一会儿）'},
  ];
}

function collectRequirements(data, requirements) {
  const characters = [];
  (requirements.characters || []).forEach((slot, index) => {
    const name = String(data[`cast_${index}_slot`] || '').trim();
    if (!name) return;
    characters.push({
      slot: name.slice(0, 40),
      count: Math.max(1, Math.min(4, Number(data[`cast_${index}_count`]) || 1)),
      function: String(data[`cast_${index}_function`] || '').trim().slice(0, 300),
      faction: String(data[`cast_${index}_faction`] || '').trim().slice(0, 160),
      stages: parseRequirementStages(data[`cast_${index}_stages`]),
      traits: slot.traits || [],
    });
  });
  const newSlot = String(data.cast_new_slot || '').trim();
  if (newSlot) {
    characters.push({
      slot: newSlot.slice(0, 40),
      count: Math.max(1, Math.min(4, Number(data.cast_new_count) || 1)),
      function: String(data.cast_new_function || '').trim().slice(0, 300),
      faction: String(data.cast_new_faction || '').trim().slice(0, 160),
      stages: parseRequirementStages(data.cast_new_stages),
    });
  }
  const factions = [];
  (requirements.factions || []).forEach((item, index) => {
    const name = String(data[`faction_${index}_name`] || '').trim();
    if (!name) return;
    factions.push({
      mode: data[`faction_${index}_mode`] === 'reuse' ? 'reuse' : 'new',
      name: name.slice(0, 160),
      goal: String(data[`faction_${index}_goal`] || '').trim().slice(0, 500),
    });
  });
  const newFaction = String(data.faction_new_name || '').trim();
  if (newFaction) {
    factions.push({
      mode: data.faction_new_mode === 'reuse' ? 'reuse' : 'new',
      name: newFaction.slice(0, 160),
      goal: String(data.faction_new_goal || '').trim().slice(0, 500),
    });
  }
  return {characters, factions};
}

async function cleanupUnboundCast(plan, unbound) {
  if (!unbound?.length) return;
  if (!window.confirm(`确定删除 ${unbound.length} 位未接入任何分卷的预生成角色吗？删除后不可恢复。`)) return;
  try {
    const result = await post(`/writing/projects/${plan.projectId}/outline-plan/cast/cleanup`);
    notify(`已清理 ${result.deleted?.length || 0} 位未接入角色。`);
    await outlineRequirementsDialog();
  } catch (error) {
    notify(`清理失败：${error.message}`, 'error');
  }
}

async function outlineRequirementsDialog() {
  const plan = outlinePlanDraft;
  if (!plan) return;
  const requirements = plan.requirements || {characters: [], factions: []};
  let unbound = [];
  try {
    const data = await api(`/writing/projects/${plan.projectId}/outline-plan/cast/unbound`);
    unbound = data.characters || [];
  } catch (error) { unbound = []; }
  openAction({
    title: `规划第 ${plan.volumeNumber} 卷 · 需求单`,
    description: '确认本卷需要哪些角色槽位和势力；可改人数、职能、归属，清空职能即删除该槽位。'
      + '勾选「先生成角色」会按这张清单预生成势力与配角。',
    submit: '确认需求单',
    wide: true,
    fields: requirementFields(requirements),
    extra: stack(
      muted('角色槽位只写职能与人数，具体人物由后续生成补齐；势力优先复用，新建最多 2 个。'),
      unbound.length ? stack(
        muted(`检测到 ${unbound.length} 位未接入任何分卷的预生成角色：`
          + `${unbound.slice(0, 6).map(item => item.name).join('、')}${unbound.length > 6 ? '…' : ''}。生成时会按职能优先复用。`),
        actions(button('清理这些未接入角色', () => cleanupUnboundCast(plan, unbound), 'danger'))) : null),
    send: async data => {
      const edited = collectRequirements(data, requirements);
      const model = state.modelChoice ? {model: state.modelChoice} : {};
      let mustCast = [];
      let precast = [];
      if (data.precast) {
        const factionNeeds = edited.factions || [];
        if (factionNeeds.some(item => item.mode === 'new')) {
          setBusy('正在按需求单生成势力…');
          const factionJob = await post(`/writing/projects/${plan.projectId}/outline-plan/cast/factions/tasks`,
            {requirements: factionNeeds, ...model});
          recordJob(factionJob);
          await waitForJob(factionJob.id);
        }
        const castNeeds = edited.characters || [];
        if (castNeeds.length) {
          setBusy('正在按需求单生成角色…');
          const castJob = await post(`/writing/projects/${plan.projectId}/outline-plan/cast/characters/tasks`, {
            cast_requirements: castNeeds,
            faction_names: factionNeeds.map(item => item.name).filter(Boolean),
            ...model,
          });
          recordJob(castJob);
          const detail = await waitForJob(castJob.id);
          mustCast = detail.result?.must_cast || [];
          precast = detail.result?.characters || [];
          const reusedCount = detail.result?.reused_count || 0;
          const generatedCount = detail.result?.generated_count || 0;
          if (reusedCount) {
            notify(`复用 ${reusedCount} 位未接入角色` + (generatedCount ? `，新生成 ${generatedCount} 位。` : '。'));
          }
        }
      }
      plan.requirements = edited;
      plan.must_cast = mustCast;
      plan.precast = precast;
      await startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/brief/tasks`, {
        volume_number: plan.volumeNumber, target_word_min: plan.min, target_word_max: plan.max,
        direction: plan.direction, skeleton: plan.skeleton, requirements: edited,
        must_cast: mustCast, ...model,
      }, '简报生成');
      return {};
    },
    success: () => ' ',
    after: () => {},
  });
}

function outlineBriefDialog() {
  const plan = outlinePlanDraft;
  if (!plan?.brief) return;
  const brief = plan.brief;
  openAction({
    title: `规划第 ${plan.volumeNumber} 卷 · 确认`,
    description: '核对必含事件与禁止项，确认后作为后台任务生成大纲；生成后会按简报标出缺失项。',
    submit: '生成大纲',
    wide: true,
    fields: [
      {name: 'must_events', label: '必含事件（每行一条）', type: 'textarea', value: (brief.must_events || []).join('\n'), rows: 4},
      {name: 'must_not', label: '禁止项（每行一条，可空）', type: 'textarea', value: (brief.must_not || []).join('\n'), rows: 2},
      {name: 'plant_foreshadows', label: '本卷计划新埋的伏笔（每行一条：标题｜简介，可空）', type: 'textarea',
        value: (brief.foreshadow_intent?.plant || []).map(item => item.summary ? `${item.title}｜${item.summary}` : item.title).join('\n'),
        rows: 3},
      ...(plan.ledger?.open_items || []).filter(item => item.id).slice(0, 10).map(item => ({
        name: `foreshadow_${item.id}`, type: 'checkbox', value: false,
        label: `本卷回收：${item.title}${item.category ? `（${item.category}）` : ''}`,
      })),
      {name: 'auto_profiles', type: 'checkbox', value: true,
        label: '自动生成预生成角色的阶段档案（推荐）'},
      ...(brief.must_cast || []).filter(item => item.character_id).map(item => ({
        name: `mustcast_${item.character_id}`,
        label: `${item.name || '角色'}（${item.role || '角色'}）出场阶段（逗号分隔）`,
        value: (item.stages || []).join(','),
      })),
      {name: 'instruction', label: '补充要求（可选）', type: 'textarea', maxlength: 2000, rows: 2},
    ],
    extra: stack(
      panel('本卷简报', stack(
        prose(`${brief.function}：${brief.theme}`),
        brief.opening_strategy ? prose(`开篇策略：${brief.opening_strategy}`) : null,
        ...(brief.stages || []).map(stage => prose(`阶段 ${stage.index}：${stage.goal} → ${stage.result}`)),
        brief.ending_hook ? prose(`卷末钩子：${brief.ending_hook}`) : null)),
      outlinePlanRequirementsPanel(plan.requirements),
      outlinePlanPrecastPanel(plan.precast),
      muted(`字数区间：${plan.min}—${plan.max} 字`)),
    send: async data => {
      const consume = (plan.ledger?.open_items || [])
        .filter(item => item.id && data[`foreshadow_${item.id}`])
        .map(item => Number(item.id));
      const plant = String(data.plant_foreshadows || '').split('\n').map(line => line.trim()).filter(Boolean)
        .map(line => {
          const [title, ...rest] = line.split(/[｜|]/);
          return {title: title.trim(), summary: rest.join('｜').trim()};
        }).filter(item => item.title);
      const mustCast = (brief.must_cast || []).map(item => ({
        ...item,
        stages: parseRequirementStages(data[`mustcast_${item.character_id}`]
          ?? (item.stages || []).join(',')),
      }));
      const payload = {
        volume_number: plan.volumeNumber,
        target_word_min: plan.min,
        target_word_max: plan.max,
        volume_theme: plan.skeleton?.theme || brief.theme,
        plot_progression: plan.plot_progression || '',
        instruction: data.instruction || '',
        brief: {
          ...brief,
          must_events: String(data.must_events || '').split('\n').map(item => item.trim()).filter(Boolean),
          must_not: String(data.must_not || '').split('\n').map(item => item.trim()).filter(Boolean),
          auto_profiles: Boolean(data.auto_profiles),
          must_cast: mustCast,
          foreshadow_intent: {...(brief.foreshadow_intent || {}), consume, plant},
        },
        ...(state.modelChoice ? {model: state.modelChoice} : {}),
      };
      await startPlanTask(`/writing/projects/${plan.projectId}/outline/tasks`, payload, '大纲生成');
      return {};
    },
    success: () => ' ',
    after: () => {},
  });
}

async function startDirectionsTask() {
  const plan = outlinePlanDraft;
  if (!plan) return;
  await startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/directions/tasks`, {
    volume_number: plan.volumeNumber, target_word_min: plan.min, target_word_max: plan.max,
    ...(state.modelChoice ? {model: state.modelChoice} : {}),
  }, '方向生成');
}

function outlineResumeDialog(draft) {
  const plan = outlinePlanDraft;
  if (!plan) return;
  const saved = draft.state || {};
  Object.assign(plan, {
    volumeNumber: saved.volumeNumber || plan.volumeNumber,
    min: saved.min || plan.min, max: saved.max || plan.max,
    direction: saved.direction || null, skeleton: saved.skeleton || null,
    requirements: saved.requirements || null, brief: saved.brief || null,
    candidates: saved.candidates || [], must_cast: saved.must_cast || [],
    plot_progression: saved.plot_progression || '', precast: saved.precast || [],
  });
  openAction({
    title: `继续规划第 ${plan.volumeNumber} 卷`,
    description: `上一次已保存到「${draft.stage}」阶段，可以接着做，也可以重新开始。`,
    submit: '继续',
    fields: [],
    extra: stack(
      muted(`草稿更新时间：${draft.updated_at || '未知'}`),
      actions(button('重新开始', async () => {
        try {
          await api(`/writing/projects/${plan.projectId}/outline-plan/draft`,
            {method: 'DELETE', filters: {volume_number: plan.volumeNumber}});
        } catch (error) { /* 草稿不存在时不影响重新开始 */ }
        action.close();
        await startDirectionsTask();
      }, 'secondary'))),
    send: async () => ({}),
    success: () => ' ',
    after: () => continuePlanStage(draft.stage),
  });
}

function continuePlanStage(stage) {
  const plan = outlinePlanDraft;
  if (!plan) return;
  if (stage === 'skeleton' && plan.skeleton) return outlineSkeletonDialog();
  if (stage === 'requirements' && plan.requirements) {
    return startPlanTask(`/writing/projects/${plan.projectId}/outline-plan/requirements/tasks`, {
      volume_number: plan.volumeNumber, target_word_min: plan.min, target_word_max: plan.max,
      direction: plan.direction, skeleton: plan.skeleton,
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    }, '需求单生成');
  }
  if (stage === 'brief' && plan.brief) {
    plan.precast = (plan.brief.must_cast || []).map(item => ({
      character_id: item.character_id, name: item.name, role: item.role}));
    return outlineBriefDialog();
  }
  if (stage === 'direction' && plan.candidates?.length) return outlineDirectionDialog();
  return startDirectionsTask();
}

async function outlinePlanDialog() {
  if (state.busy || !state.project || state.worlds.length !== 1) return;
  const projectId = state.project.id;
  let {min, max, volumeNumber} = outlinePlanRange();
  setBusy('正在检查规划草稿…');
  try {
    const ledger = await api(`/writing/projects/${projectId}/outline-plan/ledger`, {filters: {volume_number: volumeNumber}});
    if (state.project?.id !== projectId) return;
    const previous = ledger.ledger?.previous_volume;
    if (previous?.target_word_min) min = previous.target_word_min;
    if (previous?.target_word_max) max = previous.target_word_max;
    outlinePlanDraft = {
      projectId, volumeNumber, min, max,
      ledger: ledger.ledger, snapshot: ledger.snapshot,
      direction: null, skeleton: null, requirements: null, brief: null, candidates: [],
      plot_progression: '', precast: [], must_cast: [],
    };
    let draft = null;
    try {
      draft = await api(`/writing/projects/${projectId}/outline-plan/draft`, {filters: {volume_number: volumeNumber}});
    } catch (error) { draft = null; }
    setBusy();
    if (draft?.draft?.state && Object.keys(draft.draft.state).length) {
      outlineResumeDialog(draft.draft);
      return;
    }
    await startDirectionsTask();
  } catch (error) {
    setBusy();
    notify(`规划资料读取失败：${error.message}`, 'error');
  }
}

async function outlineDialog(prefill = null) {
  const id = state.project.id;
  const requestingAccount = account;
  let selection;
  try { selection = await api('/novel-assistant/outline-skills', {filters: {genre: state.project.genre || ''}}); }
  catch (error) { if (account === requestingAccount) notify(`大纲技能加载失败：${error.message}`, 'error'); return; }
  if (account !== requestingAccount || state.project?.id !== id) return;
  const nextVolumeNumber = Math.max(0, ...(state.volumes || []).map(row => Number(row.volume_number) || 0)) + 1;
  const totalWords = Number(state.project?.target_word_count) || 300000;
  const ratio = state.project?.volume_ratio || '';
  openAction({title: '生成本卷大纲', description: `每次只生成一卷，已有大纲会保留。按全书总字数和分卷比例自动计算本卷预算；比例串的位数就是卷数，卷号决定取第几段权重。本卷将作为大纲 v${state.outlines.length + 1} 保存。${selection.notice}。`,
    submit: '生成并保存本卷',
    fields: [numberField('volume_number', '卷号', nextVolumeNumber, 1, 1000),
      numberField('total_word_count', '全书总字数', totalWords, 1000, 10000000),
      {name: 'volume_ratio', label: '分卷比例（343/352/3223；留空=按总卷数等分）', type: 'text',
        value: ratio, maxlength: 20, placeholder: '例如 343：三卷 30%/40%/30%'},
      numberField('volume_count', '总卷数（无比例时等分）', Math.max(1, nextVolumeNumber), 1, 5),
      {...volumeThemeField, value: prefill?.volumeTheme || ''},
      {...plotProgressionField, value: prefill?.plotProgression || ''},
      {...noteField, value: prefill?.instruction || ''}],
    useModel: true,
    extra: element('p', {class: 'notice'}, '本卷预算 = 全书总字数 × 本卷权重 / 权重和，并在 ±5% 内折算章节区间；实际保存到分卷的 target_word_min/max 是本卷预算。大纲只规划剧情结构，伏笔由章节规划写入。'),
    taskPath: `/writing/projects/${id}/outline/tasks`,
  });
  attachOutlineSuggestButton(id, nextVolumeNumber);
}

function attachOutlineSuggestButton(projectId, volumeNumber) {
  const theme = document.querySelector('#action-fields textarea[name=volume_theme]');
  const progression = document.querySelector('#action-fields textarea[name=plot_progression]');
  if (!theme || !progression) return;
  const themeField = theme.closest('label');
  const progressionField = progression.closest('label');
  themeField.classList.add('ai-field');
  progressionField.classList.add('ai-field');

  const addButton = (field, text) => {
    const status = muted('');
    const button = element('button', {type: 'button', class: 'ai-help outline-ai'}, text);
    field.append(button, status);
    return {button, status};
  };
  const themeHelp = addButton(themeField, '✦ AI帮写');
  const plotHelp = addButton(progressionField, '✦ AI帮写');

  theme.addEventListener('input', () => theme.classList.remove('input-invalid'));

  const requestSuggestion = async (target, help, requireTheme) => {
    const currentTheme = theme.value.trim();
    if (requireTheme && !currentTheme) {
      theme.classList.add('input-invalid');
      theme.focus();
      help.status.textContent = '请先填写本卷大纲主题，再生成剧情规划。';
      notify('请先填写本卷大纲主题，再使用剧情规划 AI帮写。', 'error', 4000);
      return;
    }
    const number = Number(document.querySelector('#action-fields [name=volume_number]')?.value) || volumeNumber;
    const min = Number(document.querySelector('#action-fields [name=target_word_min]')?.value) || 0;
    const max = Number(document.querySelector('#action-fields [name=target_word_max]')?.value) || 0;
    const instruction = document.querySelector('#action-fields [name=instruction]')?.value || '';
    const original = help.button.textContent;
    help.button.disabled = true;
    help.button.textContent = '正在读取上一卷…';
    help.status.textContent = '';
    try {
      const result = await post(`/writing/projects/${projectId}/outline/suggest`, {
        volume_number: number, volume_theme: currentTheme, target_word_min: min, target_word_max: max,
        instruction, ...(state.modelChoice ? {model: state.modelChoice} : {}),
      });
      if (target === 'theme' || target === 'both') {
        theme.value = result.volume_theme || currentTheme;
        theme.dispatchEvent(new Event('input'));
      }
      progression.value = result.plot_progression || '';
      progression.dispatchEvent(new Event('input'));
      help.status.textContent = target === 'progression'
        ? '已按本卷主题补全剧情进展，请核对后生成。'
        : '已根据上一卷大纲和章节规划补全，请核对后生成。';
      notify(target === 'progression' ? 'AI 已补全本卷剧情进展。' : 'AI 已补全本卷主题和剧情进展。');
    } catch (error) {
      help.status.textContent = `AI帮写失败：${error.message}`;
      notify(`AI帮写失败：${error.message}`, 'error');
    } finally {
      help.button.disabled = false;
      help.button.textContent = original;
    }
  };

  themeHelp.button.onclick = () => requestSuggestion('both', themeHelp, false);
  plotHelp.button.onclick = () => requestSuggestion('progression', plotHelp, true);
}

function exportDialog() {
  const projectId = state.project.id;
  const requestingAccount = account;
  const selection = new Set();
  let chapterPage = null;
  let loading = false;
  const picker = element('fieldset', {class: 'export-chapters', hidden: true},
    element('legend', {}, '选择导出章节'));
  const count = muted('已选择 0 章（可跨页选择）');
  const chapterList = element('div', {class: 'mini-list'});
  const paging = element('div', {class: 'paging'});
  function updateCount() { count.textContent = `已选择 ${selection.size} 章（可跨页选择）`; }
  function renderChoices() {
    updateCount();
    chapterList.replaceChildren(...chapterPage.items.map(row => {
      const hasContent = Boolean(row.content?.trim());
      return element('label', {class: 'reuse-character'},
        element('input', {type: 'checkbox', value: row.id, checked: selection.has(row.id),
          disabled: !hasContent, 'aria-label': `导出第 ${row.chapter_number} 章`, change: event => {
            if (event.target.checked) selection.add(row.id);
            else selection.delete(row.id);
            updateCount();
          }}),
        element('span', {}, element('strong', {}, `第 ${row.chapter_number} 章 · ${row.title || '未命名'}`),
          muted(hasContent ? `${row.word_count ?? 0} 字` : '暂无正文，无法导出')));
    }));
    if (!chapterPage.items.length) chapterList.append(muted('暂无章节。'));
    paging.replaceChildren(
      button('上一页', () => loadChoices(chapterPage.offset - pageSize), 'secondary', !chapterPage.offset),
      `第 ${Math.floor(chapterPage.offset / pageSize) + 1} 页`,
      button('下一页', () => loadChoices(chapterPage.offset + pageSize), 'secondary', !chapterPage.has_more));
  }
  async function loadChoices(offset = 0) {
    if (loading) return;
    loading = true;
    chapterList.replaceChildren(muted('正在读取章节…'));
    paging.replaceChildren();
    try {
      const page = await api('/chapters', {filters: {project_id: projectId, limit: pageSize, offset}});
      if (task !== options || !action.open || account !== requestingAccount) return;
      chapterPage = page;
      renderChoices();
    } catch (error) {
      if (task === options && action.open && account === requestingAccount) {
        chapterList.replaceChildren(muted(`章节读取失败：${error.message}`), button('重试读取章节', () => loadChoices(offset)));
      }
    } finally { loading = false; }
  }
  picker.append(count, actions(
    button('全选本页', () => {
      if (loading || !chapterPage) return;
      for (const row of chapterPage.items) if (row.content?.trim()) selection.add(row.id);
      renderChoices();
    }),
    button('清空选择', () => { selection.clear(); updateCount(); if (!loading && chapterPage) renderChoices(); })
  ), chapterList, paging);
  const capacitor = window.Capacitor;
  const nativeExport = capacitor?.isNativePlatform?.() && capacitor.isPluginAvailable?.('NovelExport') ?
    (capacitor.Plugins?.NovelExport || capacitor.registerPlugin('NovelExport')) : null;
  const options = {title: '导出小说', description: '下载 ZIP 压缩包，每章一个文件，按全书章号排序。可导出全部正文或跨页勾选章节，自动跳过空正文；附带的大纲单独保存为文件。正在生成但尚未保存的内容不包含在压缩包中。',
    submit: nativeExport ? '导出并选择保存位置' : '导出并下载', pending: '正在准备导出文件…', fields: [
      {name: 'format', label: '章节文件格式', type: 'select', value: 'txt', choices: [
        {value: 'txt', label: 'TXT 文本（适合阅读）'}, {value: 'md', label: 'Markdown（保留标题层级）'}]},
      {name: 'scope', label: '导出范围', type: 'select', value: 'all', choices: [
        {value: 'all', label: '全部章节'}, {value: 'selected', label: '选择章节'}], change: event => {
        picker.hidden = event.target.value !== 'selected';
        if (!picker.hidden && !chapterPage) void loadChoices();
      }},
      {name: 'outline_id', label: '附带大纲', type: 'select', value: '', choices: [
        {value: '', label: '不附带大纲，只导出正文'},
        ...state.outlines.map(row => ({value: row.id, label: `大纲 v${row.version_no}`}))]},
    ], extra: picker,
    send: async ({format, outline_id, scope}) => {
      if (scope === 'selected' && !selection.size) throw new Error('请至少选择一个有正文的章节。');
      const data = scope === 'selected' ? {format, ...(outline_id ? {outline_id: Number(outline_id)} : {}),
        chapter_ids: [...selection]} : null;
      const query = new URLSearchParams({format, ...(outline_id ? {outline_id} : {})});
      const url = `${API_BASE_URL}/projects/${projectId}/export${data ? '' : `?${query}`}`;
      if (nativeExport) {
        const token = getAuthToken();
        try { return {...await nativeExport.saveNovel({url, token, format, ...(data ? {data} : {})}), native: true}; }
        catch (error) {
          if (String(error.code) === '401' && getAuthToken() === token) {
            setAuthToken();
            window.dispatchEvent(new Event('aitxt:unauthorized'));
          }
          throw error;
        }
      }
      const response = await authenticatedFetch(url, {cache: 'no-store', ...(data ? {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
      } : {})});
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(typeof body?.detail === 'string' ? body.detail : `导出失败（${response.status}）`);
      }
      let filename = `novel-${projectId}.zip`;
      const encoded = response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      if (encoded) {
        try { filename = decodeURIComponent(encoded); } catch { /* Use the fallback filename. */ }
      }
      return {blob: await response.blob(), filename};
    },
    success: result => result.cancelled ? '已取消导出保存。' : result.native ?
      `小说已保存：${result.filename}` : '小说文件已准备好，已发起下载。',
    after: ({blob, filename, native}) => {
      if (native) return;
      const url = URL.createObjectURL(blob);
      const link = element('a', {href: url, download: filename, hidden: true});
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    },
  };
  openAction(options);
}

async function outlineRewriteDialog(outline) {
  const currentVolume = state.volume || state.volumes?.[0];
  const volumeNumber = currentVolume?.volume_number || 1;
  const totalWords = Number(state.project?.target_word_count) || (Number(currentVolume?.target_word_max) * 3) || 300000;
  const ratio = state.project?.volume_ratio || '';
  openAction({title: '重写本卷大纲', description: `基于大纲 v${outline.version_no}、当前分卷和现有角色重写这一卷，结果保存为新版本。按全书总字数和分卷比例重算本卷预算。`,
    submit: '重写并保存本卷', fields: [numberField('volume_number', '卷号', volumeNumber, 1, 1000),
      numberField('total_word_count', '全书总字数', totalWords, 1000, 10000000),
      {name: 'volume_ratio', label: '分卷比例（343/352/3223；留空=按总卷数等分）', type: 'text',
        value: ratio, maxlength: 20, placeholder: '例如 343：三卷 30%/40%/30%'},
      numberField('volume_count', '总卷数（无比例时等分）', Math.max(1, volumeNumber), 1, 5),
      volumeThemeField, plotProgressionField,
      {...noteField, label: '重写要求（可选）', placeholder: '例如：保留主线，加强本卷冲突，调整结尾'}],
    useModel: true,
    extra: element('p', {class: 'notice'}, '重写会按当前全书总字数和比例重算本卷预算，并写入新版分卷；旧版本的分卷预算不变。'),
    taskPath: `/writing/outlines/${outline.id}/rewrite/tasks`});
}

function characterRegeneratePicker() {
  const characters = state.characters || [];
  if (!characters.length) { notify('当前还没有可重新生成的角色档案。', 'error'); return; }
  overviewParameterDialog('按要求重新生成角色档案', stack(
    muted('选择要重写的角色。姓名、性别、身份、势力和既有关系会保留，只重写档案内容。'),
    element('div', {class: 'compact-select-grid'}, ...characters.map(row =>
      element('button', {type: 'button', class: 'compact-card',
        click: () => closeActionThen(() => characterRegenerateDialog(row))},
        element('strong', {}, row.name), element('small', {}, row.role || '角色'))))));
}

function characterRegenerateDialog(row) {
  openAction({
    title: `重新生成角色档案 · ${row.name}`,
    description: '保留姓名、性别、身份、势力和既有关系，按补充要求重写性格、背景、目标、动机、弱点、成长弧线和能力。生成后覆盖当前角色档案，并通过任务中心执行。',
    submit: '后台重新生成',
    fields: [{...noteField, label: '重新生成要求', required: true,
      placeholder: '例如：让角色更克制，强化与主角的目标冲突，补全能力代价'}],
    useModel: true,
    taskPath: `/writing/characters/${row.id}/regenerate/tasks`,
  });
}

const protagonistModeChoices = [
  {value: 'dual', label: '双主角：一位男主 + 一位女主'},
  {value: 'single_male', label: '单主角：只有男主'},
  {value: 'single_female', label: '单主角：只有女主'},
  {value: 'ensemble', label: '群像：3—5 位主角，性别不限'},
];

function coreCharacterDialog() {
  const selectedOutlineId = state.outlines.find(row => row.id === state.characterOutlineId)?.id || state.outlines[0]?.id || '';
  const outlineChoices = [{value: '', label: state.outlines.length ? '自动使用最新大纲并绑定阶段档案' : '尚无大纲，暂生成基础档案'},
    ...state.outlines.map(row => ({value: row.id, label: `大纲 v${row.version_no} · 绑定主线与阶段档案`}))];
  const currentMode = state.project?.protagonist_mode || 'dual';
  openAction({title: '生成主角', description: state.outlines.length ?
    '按主角配置生成，并根据选定大纲建立阶段档案。主角已存在时不能再次生成；后续人物请使用配角生成。' :
    '按主角配置生成。生成大纲后可为他们补充分卷阶段档案。',
    submit: '后台生成并保存', fields: [
      {name: 'protagonist_mode', label: '主角配置', type: 'select', value: currentMode, choices: protagonistModeChoices},
      {name: 'outline_id', label: '依据大纲', type: 'select', value: selectedOutlineId, choices: outlineChoices}, noteField],
    payload: data => {
      const {outline_id, ...values} = data;
      return outline_id ? {...values, outline_id: Number(outline_id)} : values;
    },
    useModel: true,
    taskPath: `/writing/projects/${state.project.id}/characters/core/tasks`});
}

async function supportingCharacterDialog(preferredVolume) {
  const outlineId = preferredVolume?.outline_id || state.characterOutlineId || state.outlines[0]?.id;
  if (!outlineId) return;
  const projectId = state.project.id;
  const requestingAccount = account;
  const outline = state.outlines.find(row => row.id === outlineId);
  let volumes;
  try { volumes = await allRows('/outline-volumes', {outline_id: outlineId}); }
  catch (error) { if (account === requestingAccount) notify(`分卷读取失败：${error.message}`, 'error'); return; }
  if (account !== requestingAccount || state.project?.id !== projectId) return;
  if (!volumes.length) { notify('该大纲还没有分卷，请先完成分卷大纲。', 'error'); return; }
  const selectedVolume = volumes.find(row => row.id === preferredVolume?.id) || volumes[0];
  const reuse = element('fieldset', {class: 'reuse-characters', hidden: true});
  let requestSequence = 0;
  let selectionReady = false;
  const options = {title: '根据分卷大纲生成配角', description: `使用大纲 v${outline.version_no} 生成角色和阶段档案。AI 会根据本卷剧情节点自动决定需要新增多少配角；第二卷起可复用前卷配角，章节规划阶段会再做一次出场分配。`,
    submit: '后台生成并保存', fields: [
      {name: 'volume_id', label: '目标分卷', type: 'select', value: selectedVolume.id,
        choices: volumes.map(row => ({value: row.id, label: `第 ${row.volume_number} 卷 · ${row.title}`})),
        change: event => loadReuse(Number(event.target.value))}, noteField], extra: reuse,
    useModel: true,
    taskPath: `/writing/outlines/${outlineId}/characters/supporting/tasks`,
    payload: (data, form) => {
      if (!selectionReady) throw new Error('请等待前卷配角读取完成。');
      const reuseIds = form.getAll('reuse_character_ids').map(Number);
      return {...data, volume_id: Number(data.volume_id), reuse_character_ids: reuseIds};
    }};
  async function loadReuse(volumeId) {
    const sequence = ++requestSequence;
    const volume = volumes.find(row => row.id === volumeId);
    selectionReady = false;
    reuse.replaceChildren(element('legend', {}, '复用前卷配角'), muted('正在读取前卷配角…'));
    reuse.hidden = volume.volume_number === 1;
    if (reuse.hidden) { selectionReady = true; return; }
    try {
      const result = await api(`/writing/volumes/${volumeId}/reusable-characters`);
      if (sequence !== requestSequence || task !== options || account !== requestingAccount) return;
      reuse.replaceChildren(element('legend', {}, '复用前卷配角'),
        muted('勾选后会接续以往戏份，为角色安排本卷的新行动和冲突。'),
        ...result.items.map(row => element('label', {class: 'reuse-character'},
          element('input', {type: 'checkbox', name: 'reuse_character_ids', value: row.id}),
          element('span', {}, element('strong', {}, row.name), ' ', pill(row.role),
            ...row.previous_scenes.map(scene => muted(`第 ${scene.volume_number} 卷《${scene.title}》：${scene.scenes}`))))),
        ...(!result.items.length ? [muted('前面的分卷还没有可复用的配角，请先生成前卷配角，或在本卷新增配角。')] : []));
      selectionReady = true;
    } catch (error) {
      if (sequence !== requestSequence || task !== options || account !== requestingAccount) return;
      reuse.replaceChildren(element('legend', {}, '复用前卷配角'), muted(`读取失败：${error.message}`),
        button('重试', () => loadReuse(volumeId)));
    }
  }
  openAction(options);
  if (task === options) await loadReuse(selectedVolume.id);
}

async function characterProfileDialog(preferredVolume = null, characterId = null) {
  const outlineId = preferredVolume?.outline_id || state.characterOutlineId || state.outlines[0]?.id;
  if (!outlineId) return;
  const projectId = state.project.id;
  const requestingAccount = account;
  let volumes, characters;
  try { [volumes, characters] = await Promise.all([
    allRows('/outline-volumes', {outline_id: outlineId}), allRows('/characters', {project_id: projectId}),
  ]); }
  catch (error) { if (account === requestingAccount) notify(`档案资料读取失败：${error.message}`, 'error'); return; }
  if (account !== requestingAccount || state.project?.id !== projectId) return;
  if (!volumes.length || !characters.length) { notify('请先生成分卷大纲和角色基础档案。', 'error'); return; }
  const selected = volumes.find(row => row.id === preferredVolume?.id) || volumes[0];
  const choices = element('fieldset', {class: 'reuse-characters'}, element('legend', {}, '选择角色'),
    ...characters.map(row => element('label', {class: 'reuse-character'},
      element('input', {type: 'checkbox', name: 'profile_character_ids', value: row.id, checked: row.id === characterId}),
      element('span', {}, element('strong', {}, row.name), ' ', pill(row.role)))));
  const options = {title: '生成角色阶段档案', description: '根据大纲生成本部分行动、阶段结果和进度关系。基础人物档案保留；所选角色在目标分卷的阶段档案会更新。未来结局仅作为计划保存。',
    submit: '后台生成并保存', fields: [
      {name: 'volume_id', label: '目标分卷', type: 'select', value: selected.id,
        choices: volumes.map(row => ({value: row.id, label: `第 ${row.volume_number} 卷 · ${row.title}`})),
        change: event => { options.taskPath = `/writing/volumes/${Number(event.target.value)}/character-profiles/tasks`; }}, noteField], extra: choices,
    taskPath: `/writing/volumes/${selected.id}/character-profiles/tasks`,
    useModel: true,
    payload: (data, form) => {
      const ids = form.getAll('profile_character_ids').map(Number);
      if (!ids.length || ids.length > 20) throw new Error('请选择 1—20 位角色。');
      return {character_ids: ids, instruction: data.instruction || ''};
    }};
  openAction(options);
}

function fillGapsDialog(volume) {
  const numbers = (state.volumeChapters || []).map(row => Number(row.chapter_number))
    .filter(Number.isFinite).sort((left, right) => left - right);
  const start = Number(volume.planned_chapter_start) || (numbers[0] ?? 0);
  const end = Number(volume.planned_chapter_end) || (numbers[numbers.length - 1] ?? 0);
  const span = start && end ? `第 ${start}—${end} 章` : '本卷';
  openAction({
    title: '补齐未规划章节',
    description: `只补${span}里缺号的章节（包括末尾没规划成功的章），已有章节原样保留、不会被重写。`,
    submit: '后台补齐',
    fields: [noteField],
    useModel: true,
    taskPath: `/writing/volumes/${volume.id}/chapter-plan/tasks`,
    payload: data => ({...data, fill_gaps: true}),
  });
}

async function planDialog(volume) {
  const page = state.page;
  let start = page && !page.has_more ? Math.min((page.items.at(-1)?.chapter_number ?? 0) + 1, 4294967295) : 1;
  if (state.project) {
    try {
      const info = await api(`/writing/projects/${state.project.id}/chapter-plan/next`);
      start = Number(info.next_chapter_number) || start;
    } catch (error) {
      // 读取失败时保留本地估算；提交后后端仍会校验并给出可用章号。
    }
  }
  const foreshadowRequirement = '章节规划会按剧情自动创建新伏笔并写入伏笔表；已有伏笔在埋设或回收时同步更新状态。';
  const minWords = Number(volume.target_word_min) || 0;
  const maxWords = Number(volume.target_word_max) || 0;
  const minChapters = Math.max(1, Math.ceil(minWords / 3500) || 1);
  const maxChapters = Math.max(minChapters, Math.ceil(maxWords / 2500) || 80);
  const targetChapters = minWords || maxWords
    ? Math.max(minChapters, Math.min(maxChapters, Math.round(((minWords || maxWords) + (maxWords || minWords)) / 6000)))
    : 8;
  openAction({title: '规划整卷章节', description: `把《${volume.title}》的整卷剧情节点一次性拆成预定章节。根据本卷目标字数，预计 ${minChapters}—${maxChapters} 章（优先约 ${targetChapters} 章），每章约 2500—3500 字；章号在全书内唯一，已有章节不会被覆盖；本项目当前建议从第 ${start} 章开始。${foreshadowRequirement}`,
    submit: '规划整卷并保存', fields: [numberField('start_chapter', '起始章号', start, 1, 4294967295),
      {name: 'chapter_count', label: '本次规划章数（留空按字数预算）', type: 'number', min: 1, max: 80, value: ''},
      noteField],
    payload: data => {
      const body = {...data};
      const count = Number(body.chapter_count);
      if (count > 0) body.chapter_count = Math.min(80, Math.max(1, count)); else delete body.chapter_count;
      return body;
    },
    useModel: true,
    taskPath: `/writing/volumes/${volume.id}/chapter-plan/tasks`,
  });
}

async function ensureChapterCharacters(chapter) {
  const projectId = state.project.id;
  const requestingAccount = account;
  let characters;
  try { characters = await api('/characters', {filters: {project_id: projectId, limit: 1}}); }
  catch (error) { if (account === requestingAccount) notify(`角色信息检查失败：${error.message}`, 'error'); return; }
  if (account !== requestingAccount || state.project?.id !== projectId) return false;
  if (!characters.items.length) {
    await activate('characters');
    if (account !== requestingAccount || state.project?.id !== projectId) return false;
    notify('尚未生成角色信息，请先设置数量并生成角色，再生成正文。');
    coreCharacterDialog();
    return false;
  }
  return true;
}

async function humanizeDialog(chapter) {
  // 先去扫一遍，弹窗里直接告诉用户「现在有多少处」，改完还能对比。
  let report = null;
  try {
    report = await api(`/writing/chapters/${chapter.id}/ai-tells`);
  } catch (error) {
    notify(`AI 痕迹扫描失败：${error.message}`, 'error');
  }
  const top = (report?.findings || []).slice(0, 4)
    .map(row => `${row.label}×${row.count}`).join('、');
  const description = report
    ? `本章每千字 ${report.per_1000} 处 AI 痕迹（共 ${report.total} 处）${top ? `：${top}` : ''}。` +
      '改写会保留人物、数字、时间、地点、因果与伏笔，只动表达；改完回执会显示前后对比。'
    : '改写会去掉对比句、单句成段收尾、总结腔、套路神态、惯性副词等 AI 腔，保留原有设定与事实。';
  openAction({title: '减弱 AI 痕迹', description, submit: '改写本章',
    fields: [{name: 'strength', label: '改写力度', type: 'select', value: 'standard',
      choices: [{value: 'standard', label: '标准：按规则全面处理'},
        {value: 'light', label: '轻度：只处理最重的几条'}]},
      {...noteField, label: '补充要求（可选）', placeholder: '例如：保留原文里的短句，只改对话部分'}],
    useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/humanize/tasks`,
  });
}

async function draftDialog(chapter, mode = 'draft') {
  // 导入的书可能没有角色档案：润色/重写只改已有正文，不强制先建角色。
  if (mode === 'draft' && !await ensureChapterCharacters(chapter)) return;
  if (mode === 'rewrite') {
    openAction({title: '重写正文', description: `基于第 ${chapter.chapter_number} 章原文、角色和剧情资料重写。成功后替换当前正文并设为草稿，原审读建议清除；失败或期间章节被修改时保留原文。`,
      submit: '重写并替换正文', fields: [numberField('target_characters', '目标篇幅（字符）',
        Math.min(6000, Math.max(300, chapter.word_count || 2000)), 300, 6000),
        {...noteField, label: '重写要求（可选）', placeholder: '例如：保留情节，加强人物对话，减少重复描写'}],
      useModel: true,
          taskPath: `/writing/chapters/${chapter.id}/rewrite/tasks`});
    return;
  }
  if (mode === 'polish') {
    openAction({title: '润色正文', description: `润色第 ${chapter.chapter_number} 章，改善语言、节奏、段落衔接和对话表达；保留原有情节、人物、视角、结果与伏笔。成功后替换正文并清除旧审读建议。`,
      submit: '润色并保存', fields: [numberField('target_characters', '润色后篇幅（字符）',
        Math.min(6000, Math.max(300, chapter.word_count || 2000)), 300, 6000),
        {...noteField, label: '润色侧重（可选）', placeholder: '例如：减少重复表达，让对话更自然，保留原有文风'}],
      useModel: true,
          taskPath: `/writing/chapters/${chapter.id}/polish/tasks`});
    return;
  }
  const volume = chapterVolume(chapter);
  const budgeted = Number(volume?.target_word_min || volume?.target_word_max || 0) > 0;
  const lengthNote = budgeted
    ? '所属分卷已设置字数预算，本章篇幅按分卷预算和章节数自动折算；'
    : '未设置分卷字数预算，本章篇幅按目标篇幅控制（允许约 ±10% 浮动）；';
  openAction({title: '生成正文', description: `角色信息已就绪，为第 ${chapter.chapter_number} 章生成初稿。${lengthNote}正文保存后，可单独分析本章人物进展。`,
    submit: '写作并保存', fields: [...(budgeted ? [] : [numberField('target_characters', '目标篇幅（字符）',
      2000, 300, 6000)]), noteField],
    useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/draft/tasks`,
  });
}
async function continueChapterDialog(chapter) {
  const hasCharacters = (state.characters || []).length > 0;
  if (!hasCharacters && !await ensureChapterCharacters(chapter)) return;
  const available = Math.max(300, 30000 - chapter.content.length);
  openAction({title: '续写本章', description: `从第 ${chapter.chapter_number} 章正文结尾接着写，只生成新增内容并追加到原文。续写会沿用当前视角与场景，遵守章节规划和人物设定；章节原文发生变化时会取消追加。`,
    submit: '续写并追加', fields: [numberField('target_characters', '续写篇幅（字符）',
      Math.min(1600, available), 300, 6000),
      {...noteField, label: '续写要求（可选）', placeholder: '例如：让主角先确认来信来源，再进入下一场对话'}],
    useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/continue/tasks`,
  });
}

function progressAnalysisDialog(chapter) {
  openAction({title: '分析本章人物进展',
    description: `只读取第 ${chapter.chapter_number} 章已保存正文，提取已发生的人物行动、截至本章状态和关系变化。分析不会续写或修改正文。`,
    submit: '后台开始分析', fields: [{...noteField, label: '分析要求（可选）',
      placeholder: '例如：重点核对行动结果、位置变化和人物关系'}],
    useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/character-progress/tasks`,
  });
}

async function batchDraftDialog() {
  const projectId = state.project.id;
  const requestingAccount = account;
  let chapters;
  try {
    chapters = await allRows('/chapters', {project_id: projectId, status: 'planned'});
  } catch (error) {
    if (account === requestingAccount) notify(`章节读取失败：${error.message}`, 'error');
    return;
  }
  if (account !== requestingAccount || state.project?.id !== projectId) return;
  const planned = chapters.filter(row => row.status === 'planned' && !row.content?.trim())
    .sort((left, right) => left.chapter_number - right.chapter_number);
  if (!planned.length) {
    notify('当前没有可批量生成的规划章节。请先完成章节规划，或检查已有正文。', 'error');
    return;
  }
  const selection = new Set();
  const BATCH_PAGE_SIZE = 20;
  const BATCH_COLUMNS = 5;
  let batchPage = 1;
  const batchPages = Math.max(1, Math.ceil(planned.length / BATCH_PAGE_SIZE));
  const count = muted('');
  const grid = element('div', {class: 'batch-chapter-grid'});
  const pager = element('nav', {class: 'batch-chapter-pager', 'aria-label': '待写章节分页'});
  const updateCount = () => {
    count.textContent = `已选择 ${selection.size} 章（最多 20 章，任务会按章号顺序执行）`;
  };
  const toggle = (row, checked) => {
    if (checked) {
      if (selection.size >= 20) {
        notify('批量生成一次最多选择 20 章。', 'error');
        return false;
      }
      selection.add(row.id);
    } else {
      selection.delete(row.id);
    }
    updateCount();
    return true;
  };
  function renderBatchPage() {
    const rows = planned.slice((batchPage - 1) * BATCH_PAGE_SIZE, batchPage * BATCH_PAGE_SIZE);
    grid.replaceChildren(...rows.map(row => {
      const box = element('input', {type: 'checkbox', name: 'chapter_ids', value: row.id,
        checked: selection.has(row.id)});
      box.addEventListener('change', () => {
        if (!toggle(row, box.checked)) box.checked = false;
      });
      return element('label', {class: 'batch-chapter-tile',
        title: `第 ${row.chapter_number} 章 · ${row.title || '未命名'}`},
      box,
      element('span', {class: 'batch-chapter-no'}, `第 ${row.chapter_number} 章`),
      element('strong', {}, row.title || '未命名'));
    }));
    pager.replaceChildren(
      button('上一页', () => { batchPage -= 1; renderBatchPage(); }, 'secondary', batchPage <= 1),
      element('span', {class: 'batch-chapter-page'},
        `第 ${batchPage} / ${batchPages} 页 · 共 ${planned.length} 章`),
      button('下一页', () => { batchPage += 1; renderBatchPage(); }, 'secondary', batchPage >= batchPages),
      button('本页全选', () => {
        for (const row of rows) {
          if (selection.size >= 20) { notify('批量生成一次最多选择 20 章。', 'error'); break; }
          selection.add(row.id);
        }
        updateCount();
        renderBatchPage();
      }, 'secondary', rows.every(row => selection.has(row.id))),
      button('清空已选', () => {
        selection.clear();
        updateCount();
        renderBatchPage();
      }, 'secondary', !selection.size));
  }
  updateCount();
  renderBatchPage();
  const choices = element('fieldset', {class: 'reuse-characters'},
    element('legend', {}, `选择待写章节（每行 ${BATCH_COLUMNS} 个，每页 ${BATCH_PAGE_SIZE} 个）`),
    count, grid, pager);
  openAction({title: '批量生成正文',
    description: `从已有章节规划中选择多章，按章号逐章生成并保存正文，每章保存后立即分析人物进展。所属分卷设了字数预算的章节按预算折算篇幅，未设预算的章节按下方每章目标篇幅控制。`,
    submit: '后台开始批量写作', wide: true,
    fields: [numberField('target_characters', '每章目标篇幅（未设分卷预算时）', 2000, 300, 6000), noteField,
      ],
    extra: element('div', {}, choices),
    useModel: true,
    taskPath: `/writing/projects/${projectId}/chapters/batch-draft/tasks`,
    payload: data => {
      const ids = [...selection];
      if (!ids.length) throw new Error('请至少选择一章。');
      if (ids.length > 20) throw new Error('一次最多选择 20 章。');
      return {...data, chapter_ids: ids};
    }});
}


function reviewDialog(chapter) {
  openAction({title: '审读本章', description: '检查世界规则、人物动机、前文衔接和章节目标。审读只给建议，不会修改正文。',
    submit: '开始审读', fields: [noteField], useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/review/tasks`,
  });
}

function chapterSummaryDialog(chapter) {
  openAction({title: '生成章节事后摘要',
    description: `根据第 ${chapter.chapter_number} 章正文重写一份"实际发生了什么"的摘要：关键事件与后果、人物已知/未知/误以为、未了事项。下一章会优先用它承接。`,
    submit: '后台生成并保存', fields: [noteField], useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/summary/tasks`});
}

function conformanceDialog(chapter) {
  openAction({title: '章节符合度核对',
    description: `对照第 ${chapter.chapter_number} 章的契约，检查本章目标、必须事件、人物状态和伏笔是否落实。只核对本章，不修改正文。`,
    submit: '开始核对', fields: [noteField], useModel: true,
    taskPath: `/writing/chapters/${chapter.id}/conformance/tasks`});
}

function consistencyDialog() {
  const chapters = [...state.consistencySelection.values()].sort((a, b) => a.chapter_number - b.chapter_number);
  if (!chapters.length) return;
  const match = consistencyOutlineMatch(chapters);
  if (match.mixed) {
    notify('所选章节来自多个大纲版本，请只选择同一版本分卷下的章节。', 'error');
    return;
  }
  const versionText = match.versions.size
    ? [...match.versions.values()].map(version => `大纲 v${version}`).join(' / ')
    : `最新大纲 v${state.outlines[0]?.version_no ?? ''}`;
  openAction({title: '开始一致性核对',
    description: `对照${versionText}核对 ${chapters.map(row => `第 ${row.chapter_number} 章`).join('、')}，报告会给出偏移依据与修改建议。`,
    submit: '后台开始核对', fields: [{...noteField, placeholder: '例如：重点核对主角动机、能力边界和大纲推进方向'}],
    useModel: true,
    taskPath: `/writing/projects/${state.project.id}/consistency/tasks`,
    payload: data => ({...data, chapter_ids: chapters.map(row => row.id)})});
}

function editDialog(chapter) {
  const plan = chapter.plan && typeof chapter.plan === 'object' ? chapter.plan : null;
  openAction({title: '编辑章节', description: '保存标题、章节规划和正文。已有审读建议会清除。',
    submit: '保存修改', pending: '正在保存…', fields: [
      {name: 'title', label: '标题', value: chapter.title, maxlength: 200, type: 'text'},
      {name: 'summary', label: plan ? '一句话大纲（30—70 字）' : '章节规划',
        value: plan?.theme || chapter.summary, type: 'textarea', maxlength: plan ? 200 : 8000},
      {name: 'content', label: '正文', value: chapter.content, type: 'textarea', rows: 10, maxlength: Math.max(30000, chapter.content.length)},
    ],
    send: ({title, summary, content}) => {
      if (chapter.status === 'draft' && !content.trim()) throw new Error('草稿正文不能为空。');
      return api(`/chapters/${chapter.id}`, {method: 'PATCH', data: {title, summary, content,
        ...(plan ? {plan: {...plan, theme: summary}} : {}),
        word_count: Array.from(content).filter((letter) => !/\s/u.test(letter)).length,
        ...(chapter.status === 'planned' && content.trim() ? {status: 'draft'} : {}),
      }});
    },
    success: () => '章节修改已保存。',
    after: async () => { state.reviews.delete(chapter.id); await refreshChapter(chapter.id); },
  });
}

async function refreshChapter(id) {
  await loadChapter(id);
  await loadChapters(state.page?.offset ?? 0, id);
}

let session = {id: null, values: {}, question: null, custom: false, done: false, busy: false, worldTemplate: null};

async function loadModels() {
  try {
    const result = await api('/models');
    state.modelOptions = result.items || [];
    state.modelSystemDefault = result.system_default || result.default || '';
    state.modelChoice = result.account_default || '';
  } catch {
    // 读取失败时按单模型处理，生成入口保持原样。
    state.modelOptions = [];
    state.modelSystemDefault = '';
    state.modelChoice = '';
  }
  syncModelPicker();
}

function syncModelPicker() {
  const control = $('current-model-control');
  const button = $('current-model-button');
  const choices = modelChoices();
  control.hidden = choices.length === 0;
  if (!choices.some(choice => choice.value === state.modelChoice)) state.modelChoice = '';
  const selected = choices.find(choice => choice.value === state.modelChoice) || choices[0];
  button.replaceChildren(
    element('span', {class: 'rail-model-button-value'}, selected?.label || ''),
    element('span', {class: 'rail-model-button-arrow', 'aria-hidden': 'true'}, '▾'));
  button.disabled = state.modelOptions.length < 2;
  const systemLabel = state.modelOptions.find(item => item.id === state.modelSystemDefault)?.model || '';
  button.title = systemLabel ? `账号主模型：选择“系统默认”时跟随系统（${systemLabel}）` : '账号主模型';
  const supportsThinking = modelSupportsThinking();
  const thinking = $('thinking-toggle');
  const thinkingControl = $('thinking-control');
  if (thinking) {
    thinking.checked = Boolean(state.thinking) && supportsThinking;
    thinking.disabled = !supportsThinking;
  }
  if (thinkingControl) {
    thinkingControl.classList.toggle('thinking-disabled', !supportsThinking);
    thinkingControl.title = supportsThinking
      ? '关闭后请求模型不再输出思考过程，可缓解长时间“过度思考”；部分网关不支持，会自动忽略'
      : '当前所选模型不支持深度思考，开关已禁用';
  }
}

function openModelPicker() {
  if (!state.modelOptions.length || state.modelOptions.length < 2) return;
  let selected = state.modelChoice;
  const list = element('div', {class: 'model-picker-groups'});
  const render = () => {
    const choices = modelChoices();
    const groups = [
      {title: '默认', items: choices.filter(choice => choice.value === '')},
      {title: '支持深度思考', items: choices.filter(choice => choice.value !== '' && choice.thinking)},
      {title: '不支持深度思考', items: choices.filter(choice => choice.value !== '' && !choice.thinking)},
    ].filter(group => group.items.length);
    list.replaceChildren(...groups.map(group => element('div', {class: 'model-picker-group'},
      element('div', {class: 'model-picker-group-title'}, group.title),
      element('div', {class: 'model-picker-options'}, ...group.items.map(choice => element('button', {
        type: 'button',
        class: `model-picker-option${choice.value === selected ? ' selected' : ''}`,
        'aria-pressed': choice.value === selected ? 'true' : 'false',
        click: () => { selected = choice.value; render(); },
      },
      element('span', {class: 'model-picker-name'}, choice.label),
      element('span', {class: 'model-picker-detail'}, choice.detail || ''),
      choice.value === selected ? element('span', {class: 'model-picker-check', 'aria-hidden': 'true'}, '✓') : null))))));
  };
  render();
  openAction({
    title: '选择账号主模型',
    description: '选择后设为当前账号的默认模型；选择「系统默认」则跟随系统主模型。',
    submit: '确定',
    fields: [],
    extra: list,
    send: async () => api('/models/default', {method: 'PUT', data: {model: selected || null}}),
    success: result => {
      state.modelOptions = result.items || state.modelOptions;
      state.modelSystemDefault = result.system_default || state.modelSystemDefault;
      state.modelChoice = result.account_default || '';
      syncModelPicker();
      const chosen = state.modelChoice
        ? (state.modelOptions.find(item => item.id === state.modelChoice)?.model || state.modelChoice) : '';
      const system = state.modelOptions.find(item => item.id === state.modelSystemDefault)?.model || '';
      return state.modelChoice ? `已将 ${chosen} 设为账号主模型。`
        : (system ? `已改为跟随系统默认模型（${system}）。` : '已改为跟随系统默认模型。');
    },
  });
}

const worldTemplateFieldDefs = [
  {name: 'target_word_count', label: '全书预期字数（字）', placeholder: '例如：1000000', kind: 'number'},
  {name: 'core_concept', label: '核心概念（这是一个______的世界）', placeholder: '例如：潮汐会带走旧物的旧港', required: true},
  {name: 'special_feature', label: '最特殊之处在于', placeholder: '例如：每逢满潮，沉没的街道会短暂归来'},
  {name: 'genre', label: '类型', placeholder: '例如：都市悬疑'},
  {name: 'tone', label: '基调', placeholder: '例如：冷峻、克制的希望'},
  {name: 'era', label: '时代', placeholder: '例如：近未来的旧港'},
  {name: 'main_regions', label: '主要地域', placeholder: '例如：旧港、下游潮滩、地下拍卖场'},
  {name: 'civilization_level', label: '文明/科技水平', placeholder: '例如：近现代科技与潮汐秘术并存'},
  {name: 'allowed', label: '世界允许', placeholder: '例如：退潮时读取被淹没的记忆'},
  {name: 'forbidden', label: '世界禁止', placeholder: '例如：禁止在满潮时改变旧案'},
  {name: 'power_core', label: '超凡力量或核心技术', placeholder: '例如：潮汐记忆术；现实题材可留空'},
  {name: 'use_conditions', label: '使用条件', placeholder: '例如：必须站在退潮线内；不适用可留空'},
  {name: 'costs', label: '消耗或成本', placeholder: '例如：遗忘一段自己的记忆；不适用可留空'},
  {name: 'failure_consequences', label: '失败后果', placeholder: '例如：被潮水困在消失的街道；不适用可留空'},
  {name: 'countermeasures', label: '反制方式', placeholder: '例如：用锚点固定方向；不适用可留空'},
];
let worldTemplateDraft = {};
let worldTemplateMode = 'progressive';
let worldTemplateAnalyzing = false;
let worldTemplateSource = '';
let worldTemplateEnrichToken = 0;
let worldTemplateEnriching = false;
const worldTemplateDialog = $('world-template-dialog');
const novelPlanDialog = $('novel-plan-dialog');
const createWorkDialog = $('create-work-dialog');
$('close-novel-plan').onclick = () => novelPlanDialog.close();
novelPlanDialog.addEventListener('cancel', (event) => { if (state.busy) event.preventDefault(); });
$('close-create-work').onclick = () => createWorkDialog.close();
$('cancel-create-work').onclick = () => createWorkDialog.close();
createWorkDialog.addEventListener('cancel', (event) => { if (state.busy) event.preventDefault(); });
$('create-work-form').addEventListener('submit', submitCreateWork);
for (const button of document.querySelectorAll('[data-open-tag]')) {
  button.onclick = () => openTagPicker(button.dataset.openTag);
}
$('close-tag-picker').onclick = () => $('tag-picker-dialog').close();
$('tag-picker-dialog').addEventListener('cancel', (event) => { if (state.busy) event.preventDefault(); });
$('confirm-tag-picker').onclick = confirmTagPicker;
for (const id of ['create-worldview', 'create-cheat', 'create-main-plot', 'create-characters',
  'create-synopsis', 'create-requirements']) {
  const input = $(id);
  const count = $(`${id}-count`);
  input.addEventListener('input', () => { if (count) count.textContent = String(input.value.length); });
}
for (const button of document.querySelectorAll('[data-ai-field]')) {
  button.onclick = () => aiHelpCreate(button);
}

function renderWorldTemplateDialog() {
  $('world-template-modes').querySelectorAll('button').forEach(button => {
    button.className = `button ${button.dataset.templateMode === worldTemplateMode ? 'primary' : 'secondary'}`;
  });
  $('world-template-text-wrap').hidden = worldTemplateMode !== 'text';
  $('world-template-fields').replaceChildren(...worldTemplateFieldDefs.map(field => {
    const input = field.kind === 'number'
      ? element('input', {type: 'number', min: 0, max: 100000000, step: 1000, placeholder: field.placeholder,
        disabled: worldTemplateAnalyzing})
      : element('textarea', {rows: 2, maxlength: 1000, placeholder: field.placeholder,
        disabled: worldTemplateAnalyzing});
    input.value = worldTemplateDraft[field.name] || '';
    input.addEventListener('input', () => {
      worldTemplateDraft[field.name] = input.value;
      input.classList.remove('input-invalid');
    });
    return element('label', {class: 'control world-template-field', 'data-field': field.name},
      `${field.label}${field.required ? '（必填）' : '（按题材选填）'}`, input);
  }));
  const filled = worldTemplateFieldDefs.filter(field => String(worldTemplateDraft[field.name] ?? '').trim()).length;
  $('world-template-error').hidden = true;
  $('world-template-analyze-status').textContent = worldTemplateAnalyzing ? 'AI 正在理解全文并拆解…'
    : (worldTemplateEnriching ? 'AI 正在按选题补全剩余字段…' : '');
  $('world-template-analyze').disabled = worldTemplateAnalyzing;
  $('save-world-template').disabled = worldTemplateAnalyzing;
  const requiredCount = worldTemplateFieldDefs.filter(field => field.required).length;
  $('world-template-title').textContent = `世界观构造 · 已填写 ${filled} 项 · 核心 ${requiredCount} 项必填`;
  const plan = state.novelPlan;
  const note = plan
    ? `预规划：${plan.title} · 目标 ${Number(plan.target).toLocaleString()} 字 · ${plan.range} · ${plan.tagline}`
    : worldTemplateSource;
  $('world-template-plan').hidden = !note;
  $('world-template-plan').textContent = note || '';
}

const NOVEL_PLANS = [
  {id: 'short', title: '短篇', range: '8 万字内', badge: '新手友好', tone: 'short', target: 80000,
   tagline: '快速成型 · 适合练手', art: '✎',
   steps: ['填写作品信息 → 生成大纲 → 生成章节细纲 → 生成正文', '完结后可续写成长篇'],
   fit: '适合：番茄小说、知乎等平台'},
  {id: 'medium', title: '中长篇', range: '8—60 万字', badge: '进阶创作', tone: 'medium', target: 300000,
   tagline: '适合新人 · 强烈推荐', art: '▤',
   steps: ['填写作品信息 → 生成大纲 → 生成章节细纲 → 生成正文', '完结后可续写成长篇'],
   fit: '适合：番茄小说、飞卢、书旗、七猫、起点、晋江等平台'},
  {id: 'long', title: '大长篇', range: '60 万字以上', badge: '创作大师', tone: 'long', target: 1000000,
   tagline: '适合有一定经验的作家', art: '✒',
   steps: ['填写作品信息 → 生成分卷 → 生成分卷大纲 → 生成章节细纲 → 生成正文', '完结后可续写成长篇'],
   fit: '适合：番茄小说、飞卢、书旗、七猫、起点、晋江等平台'},
];

function renderNovelPlanOptions() {
  $('novel-plan-options').replaceChildren(...NOVEL_PLANS.map(plan =>
    element('button', {type: 'button', class: `novel-plan-card plan-${plan.tone}`, click: () => chooseNovelPlan(plan)},
      element('span', {class: 'novel-plan-badge'}, plan.badge),
      element('span', {class: 'novel-plan-copy'},
        element('span', {class: 'novel-plan-title'}, element('strong', {}, plan.title), element('em', {}, plan.range)),
        element('span', {class: 'novel-plan-tagline'}, plan.tagline),
        ...plan.steps.map(line => element('span', {class: 'novel-plan-step'}, `• ${line}`)),
        element('span', {class: 'novel-plan-fit'}, plan.fit)),
      element('span', {class: 'novel-plan-art', 'aria-hidden': 'true'}, plan.art))));
}

function openNovelPlanDialog() {
  if (state.busy) return;
  renderNovelPlanOptions();
  $('novel-plan-dialog').showModal();
}

function chooseNovelPlan(plan) {
  $('novel-plan-dialog').close();
  state.novelPlan = plan;
  openCreateWorkDialog(plan);
}

const createWorkTagState = {genres: [], tags: [], styles: []};
const tagPickerData = {
  genres: {
    title: '小说题材', limit: 1, placeholder: '请输入自定义类型',
    tabs: ['玄幻', '奇幻', '武侠', '仙侠', '都市', '历史', '军事'],
    groups: {
      '玄幻': ['东方玄幻', '王朝争霸', '异世大陆', '异术超能', '远古神话', '高武世界', '转世重生', '西方玄幻'],
      '奇幻': ['奇妙魔法', '魔法', '史诗奇幻', '诡秘', '异界', '神话'],
      '武侠': ['传统武侠', '江湖恩怨', '国术', '武侠幻想', '浪子异侠'],
      '仙侠': ['修真文明', '幻想修仙', '现代修真', '神话修真', '古典仙侠', '奇幻仙侠'],
      '都市': ['都市生活', '都市异能', '青春校园', '娱乐明星', '商战职场', '官场沉浮'],
      '历史': ['架空历史', '历史传记', '穿越历史', '王朝争霸'],
      '军事': ['战争幻想', '谍战特工', '军旅生涯', '抗战烽火'],
    },
  },
  tags: {
    title: '小说标签', limit: 20, placeholder: '请输入自定义标签，多个标签之间请用逗号隔开',
    tabs: ['故事背景', '故事元素', '情节标签', '热词推荐', '女主身份', '女主人设'],
    groups: {
      '故事背景': ['修仙世界', '末世基地市', '古代江湖', '现代校园', '都市娱乐', '商业职场', '古代王朝', '架空历史', '平行时空', '女尊男卑', 'abo世界', '上古神话', '商周', '秦汉', '唐宋', '盛唐', '北宋', '架空古代'],
      '故事元素': ['直播文', '聊天群文', '灵气复苏', '废土末世', '逆袭打脸', '悬疑探案', '末日求生', '无限流闯关', '快穿任务', '系统签到', '秘境探险', '甜宠无虐', '双向救赎', '相爱相杀', '师徒恋', '伪骨科', '双洁文', '权谋斗争'],
      '情节标签': ['逆袭打脸', '重生复仇', '穿书自救', '咸鱼翻身', '死对头', '替身文学', '暗恋', '青梅竹马', '一见钟情', '双向奔赴', '扮猪吃虎', '打脸', '真假千金', '女性觉醒', '空间', '系统', '古穿今', '清穿'],
      '热词推荐': ['真假千金', '斩神', '奶爸', '迪化', '神豪', '绝地逃生', '地下城', '迷雾求生', '电竞', '大秦', '大唐', '大明', '北宋', '惊悚游戏', '游戏主播', '甄嬛衍生', '还珠衍生', '神奇宝贝'],
      '女主身份': ['满级大佬', '假死重生女', '被废太子妃', '废妃之女', '民间乞丐女', '流浪少女', '复仇者', '女主逆袭', '毒妃', '妖妃', '嫡女', '庶女', '贵女', '千金', '真假千金', '孤儿', '弃妇', '寡妇'],
      '女主人设': ['冷艳', '神医', '毒医', '团宠', '马甲', '满级', '大佬', '腹黑', '病娇', '玄学', '锦鲤', '学霸', '影后', '女帝'],
    },
  },
  styles: {
    title: '小说风格（可多选）', limit: 20, placeholder: '请输入自定义风格', tabs: [],
    groups: {'': ['不限风格', '网络热梗', '幽默风趣', '简单明了', '现实写实', '口语化', '冷峻克制', '温情治愈', '轻松日常', '豪放大气', '清新自然', '丧系幽默', '平实自然', '质朴流畅', '清水文风', '口语化自然', '吐槽风', '小白风']},
  },
};
let tagPickerKind = 'genres';
let tagPickerTab = '玄幻';
let tagPickerSelection = new Set();
let tagPickerTarget = 'create';
let tagPickerConfig = null;

function openTagPickerConfig(kind, config, target, values, tab) {
  tagPickerKind = kind;
  tagPickerTarget = target;
  tagPickerConfig = config;
  tagPickerTab = tab || config.tabs[0] || '';
  tagPickerSelection = new Set(values || []);
  $('tag-picker-title').textContent = config.title;
  $('tag-picker-custom').value = '';
  $('tag-picker-custom').placeholder = config.placeholder;
  renderTagPicker();
  $('tag-picker-dialog').showModal();
}

function openTagPicker(kind) {
  const config = tagPickerData[kind];
  openTagPickerConfig(kind, config, 'create', createWorkTagState[kind], config.tabs[0]);
}

function openNewNovelChoicePicker(kind) {
  let groups = kind === 'genre' ? NEW_NOVEL_GENRE_GROUPS : NEW_NOVEL_STYLE_GROUPS;
  const current = newNovelDraft[kind] || groups[0].options[0];
  newNovelDraft[kind] = current;
  if (!groups.some(group => group.options.includes(current))) {
    groups = [...groups, {label: '自定义', options: [current]}];
  }
  const initialTab = (groups.find(group => group.options.includes(current)) || groups[0]).label;
  openTagPickerConfig(kind, {
    title: kind === 'genre' ? '选择小说题材' : '选择文风',
    limit: 1,
    placeholder: kind === 'genre' ? '请输入自定义类型' : '请输入自定义文风',
    tabs: groups.map(group => group.label),
    groups: Object.fromEntries(groups.map(group => [group.label, group.options])),
  }, 'new-novel', [current], initialTab);
}

function renderTagPicker() {
  const config = tagPickerConfig || tagPickerData[tagPickerKind];
  const tabs = $('tag-picker-tabs');
  tabs.hidden = !config.tabs.length;
  tabs.replaceChildren(...config.tabs.map(tab =>
    element('button', {type: 'button', class: 'tag-picker-tab',
      'aria-current': tab === tagPickerTab ? 'page' : 'false',
      click: () => { tagPickerTab = tab; renderTagPicker(); }}, tab)));
  const entries = config.tabs.length ? [[tagPickerTab, config.groups[tagPickerTab] || []]]
    : Object.entries(config.groups);
  $('tag-picker-groups').replaceChildren(...entries.flatMap(([group, values]) => [
    group ? element('p', {class: 'tag-picker-group-title'}, group) : null,
    element('div', {class: 'tag-picker-options'}, ...values.map(value => {
      const selected = tagPickerSelection.has(value);
      return element('button', {type: 'button', class: `tag-picker-option${selected ? ' selected' : ''}`,
        'aria-pressed': selected ? 'true' : 'false',
        click: () => {
          if (selected) tagPickerSelection.delete(value);
          else if (config.limit === 1) { tagPickerSelection.clear(); tagPickerSelection.add(value); }
          else if (tagPickerSelection.size >= config.limit) { notify(`最多选择 ${config.limit} 个。`, 'error'); return; }
          else tagPickerSelection.add(value);
          renderTagPicker();
        }}, value);
    })),
  ].filter(Boolean)));
  $('tag-picker-count').textContent = `${tagPickerSelection.size}/${config.limit}`;
}

function confirmTagPicker() {
  const config = tagPickerConfig || tagPickerData[tagPickerKind];
  const values = [...tagPickerSelection];
  for (const item of $('tag-picker-custom').value.split(/[,，、]/).map(value => value.trim()).filter(Boolean)) {
    if (!values.includes(item)) values.push(item);
  }
  if (tagPickerTarget === 'new-novel' && !values.length) {
    notify('请选择一个选项。', 'error');
    return;
  }
  if (values.length > config.limit) { notify(`最多选择 ${config.limit} 个。`, 'error'); return; }
  if (tagPickerTarget === 'new-novel') {
    newNovelDraft[tagPickerKind] = values[0];
    scheduleNewNovelAutoSave();
    $('tag-picker-dialog').close();
    render();
    return;
  }
  createWorkTagState[tagPickerKind] = values;
  renderCreateWorkTags(tagPickerKind);
  $('tag-picker-dialog').close();
}
const createWorkLabels = {genres: '题材', tags: '标签', styles: '文笔风格'};

function renderCreateWorkTags(kind) {
  const list = $(`create-${kind}-list`);
  list.replaceChildren(...createWorkTagState[kind].map((value, index) =>
    element('span', {class: 'tag-chip'}, value,
      element('button', {type: 'button', class: 'tag-remove', 'aria-label': `移除${value}`,
        click: () => { createWorkTagState[kind].splice(index, 1); renderCreateWorkTags(kind); }}, '×'))));
}

function createWorkDraft() {
  return {
    planning_type: state.novelPlan?.id || 'medium',
    target_word_count: Number($('create-target-word-count')?.value) || Number(state.novelPlan?.target) || 0,
    volume_ratio: $('create-volume-ratio')?.value.trim() || '',
    audience: document.querySelector('input[name=create-audience]:checked')?.value || 'neutral',
    genres: [...createWorkTagState.genres],
    tags: [...createWorkTagState.tags],
    styles: [...createWorkTagState.styles],
    perspective: document.querySelector('input[name=create-perspective]:checked')?.value || 'third',
    chapters: Number($('create-chapters').value) || 0,
    worldview: $('create-worldview').value.trim(),
    cheat: $('create-cheat').value.trim(),
    main_plot: $('create-main-plot').value.trim(),
    characters: $('create-characters').value.trim(),
    synopsis: $('create-synopsis').value.trim(),
    title: $('create-title').value.trim(),
    requirements: $('create-requirements').value.trim(),
    model: state.modelChoice || null,
  };
}

let creationChatSession = '';
let creationChatMessages = [];
let creationChatQuestion = null;
let creationChatValues = {};
let creationChatTitle = '';
let creationChatBusy = false;
const creationChatLabels = {genre: '小说类型', setting: '时代与背景', power_system: '力量体系',
  cheat: '金手指', protagonist: '主角设定', goal: '主角目标', tone: '故事基调', length: '篇幅规划'};

function creationChatRoot() {
  const dialog = $('create-work-dialog');
  let root = $('creation-chat-root');
  if (!root) {
    root = element('div', {class: 'creation-chat-root', id: 'creation-chat-root'});
    dialog.querySelector('.create-work-body').append(root);
  }
  return root;
}

function renderCreationChat() {
  const root = creationChatRoot();
  const values = Object.entries(creationChatValues).filter(([key, value]) => creationChatLabels[key] && value);
  const messages = element('div', {class: 'creation-chat-messages'},
    ...creationChatMessages.map(message => element('div', {class: `creation-chat-message ${message.role}`},
      element('span', {class: 'creation-chat-role'}, message.role === 'user' ? '你' : '创作助手'),
      prose(message.content))));
  const options = creationChatQuestion?.options || [];
  const optionButtons = options.map(option => element('button', {type: 'button', class: 'creation-chat-option',
    disabled: creationChatBusy, click: () => void sendCreationChat(option)}, option));
  const custom = element('input', {id: 'creation-chat-custom', maxlength: 500,
    placeholder: '也可以直接写自己的设定'});
  const composer = element('form', {class: 'creation-chat-composer'},
    custom,
    element('button', {type: 'submit', class: 'button primary', disabled: creationChatBusy}, creationChatBusy ? '发送中…' : '发送'));
  composer.addEventListener('submit', event => {
    event.preventDefault();
    const value = custom.value.trim();
    if (value) void sendCreationChat(value);
  });
  const title = element('input', {id: 'creation-chat-title', maxlength: 150, value: creationChatTitle,
    placeholder: '给作品起个名字'});
  title.addEventListener('input', () => { creationChatTitle = title.value; });
  root.replaceChildren(element('div', {class: 'creation-chat-split'},
    panel('创作对话', stack(messages,
      creationChatQuestion ? element('div', {class: 'creation-chat-question'}, optionButtons, composer) : muted('基础设定已收集完成，可以直接创建。'))),
    panel('初版设定', stack(
      values.length ? element('div', {class: 'creation-chat-values'},
        ...values.map(([key, value]) => element('div', {class: 'creation-chat-value'},
          element('span', {}, creationChatLabels[key]), element('strong', {}, value)))) : muted('对话开始后，这里会实时生成你的初版设定。'),
      element('label', {class: 'control'}, '作品名称', title),
      actions(button('创建并进入世界观向导', createProjectFromChat, 'primary', creationChatBusy || !creationChatTitle.trim()))))));
  creationChatScroll();
}

function creationChatScroll() {
  requestAnimationFrame(() => {
    const box = document.querySelector('.creation-chat-messages');
    if (box) box.scrollTop = box.scrollHeight;
  });
}

async function startCreationChat() {
  const form = $('create-work-form');
  if (form) form.hidden = true;
  creationChatRoot().replaceChildren(panel('创作对话', muted('正在连接创作助手…')));
  creationChatSession = '';
  creationChatMessages = [];
  creationChatQuestion = null;
  creationChatValues = {};
  creationChatTitle = '';
  creationChatBusy = true;
  renderCreationChat();
  try {
    const data = await api('/novel-assistant/sessions', {method: 'POST'});
    creationChatSession = data.session_id;
    creationChatValues = data.values || {};
    creationChatQuestion = data.question || null;
    creationChatMessages = [{role: 'assistant', content: data.message || '请选择故事方向。'}];
  } catch (error) {
    creationChatMessages = [{role: 'assistant', content: `创作助手连接失败：${error.message}`}];
  } finally {
    creationChatBusy = false;
    renderCreationChat();
  }
}

async function sendCreationChat(content) {
  if (!creationChatSession || creationChatBusy) return;
  creationChatMessages.push({role: 'user', content});
  creationChatBusy = true;
  renderCreationChat();
  try {
    const data = await post(`/novel-assistant/sessions/${creationChatSession}/messages`, {content});
    creationChatValues = data.values || creationChatValues;
    creationChatQuestion = data.question || null;
    creationChatMessages.push({role: 'assistant', content: data.message || '已记录。'});
  } catch (error) {
    creationChatMessages.push({role: 'assistant', content: `这一步没有完成：${error.message}`});
  } finally {
    creationChatBusy = false;
    renderCreationChat();
  }
}

async function createProjectFromChat() {
  const title = creationChatTitle.trim();
  if (!title) { notify('请先填写作品名称。', 'error'); return; }
  if (creationChatBusy) return;
  const values = creationChatValues;
  creationChatBusy = true;
  try {
    const project = await api('/projects', {method: 'POST', data: {
      title,
      genre: String(values.genre || '未定').slice(0, 80),
      setting: String(values.setting || '待在世界观向导中确认').slice(0, 500),
      tone: String(values.tone || '自然').slice(0, 200),
      target_length: String(values.length || '中长篇').slice(0, 40),
      target_word_count: Number(state.novelPlan?.target) || 0,
      premise: [values.power_system, values.cheat, values.protagonist].filter(Boolean).join('；').slice(0, 5000),
      protagonist_goal: String(values.goal || '待在世界观向导中确定').slice(0, 500),
      protagonist_mode: 'dual',
    }});
    state.projects = [project, ...(state.projects || []).filter(item => item.id !== project.id)];
    try {
      const plan = await api(`/creation-plans/projects/${project.id}`);
      await api(`/creation-plans/${plan.id}/template-refs`, {method: 'PUT', data: {
        world_ids: [...createWorkTemplateIds.world].map(Number).filter(Number.isFinite),
        character_ids: [...createWorkTemplateIds.character].map(Number).filter(Number.isFinite),
        plot_ids: [...createWorkTemplateIds.plot].map(Number).filter(Number.isFinite),
      }});
    } catch (error) {
      notify(`模板选择未保存：${error.message}`, 'error');
    }
    createWorkDialog.close();
    state.novelPlan = null;
    notify('作品已创建，先完成世界观种子向导。');
    await openProject(project.id);
    await openWorkshop();
  } catch (error) {
    notify(`创建失败：${error.message}`, 'error');
  } finally {
    creationChatBusy = false;
  }
}

const createWorkTemplateOptions = {world: [], character: [], plot: []};
const createWorkTemplateIds = {world: new Set(), character: new Set(), plot: new Set()};

function renderCreateWorkTemplateOptions(loading = false) {
  const box = $('create-template-options');
  if (!box) return;
  if (loading) {
    box.replaceChildren(muted('正在读取世界观/角色/剧情模板…'));
    return;
  }
  const groups = [
    ['world', '世界观模板', createWorkTemplateOptions.world],
    ['character', '角色模板', createWorkTemplateOptions.character],
    ['plot', '剧情模板', createWorkTemplateOptions.plot],
  ];
  const any = groups.some(([, , items]) => items.length);
  if (!any) {
    box.replaceChildren(muted('模板库暂时为空，可以直接进入世界观问询。'));
    return;
  }
  box.replaceChildren(panel('选用已有模板（可选）', stack(
    muted('钩选后会和后续问询一起构造世界观、初版大纲与第一批角色；不选则完全由问询生成。'),
    element('div', {class: 'create-template-groups'}, ...groups.map(([kind, title, items]) =>
      element('div', {class: 'create-template-group'},
        element('h3', {}, `${title}（${items.length}）`),
        ...items.map(item => element('label', {class: 'create-template-choice'},
          element('input', {type: 'checkbox', checked: createWorkTemplateIds[kind].has(String(item.id)),
            change: event => {
              if (event.target.checked) createWorkTemplateIds[kind].add(String(item.id));
              else createWorkTemplateIds[kind].delete(String(item.id));
            }}),
          element('strong', {}, item.name),
          item.source ? muted(item.source) : null,
          item.role_position ? pill(item.role_position) : item.category ? pill(item.category)
            : item.template_type ? pill(item.template_type) : null))))))));
}

async function loadCreateWorkTemplateOptions() {
  renderCreateWorkTemplateOptions(true);
  const [world, character, plot] = await Promise.all([
    api('/world-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
    api('/character-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
    api('/plot-templates', {filters: {limit: 200}}).then(data => data.items || []).catch(() => []),
  ]);
  createWorkTemplateOptions.world = world;
  createWorkTemplateOptions.character = character;
  createWorkTemplateOptions.plot = plot;
  renderCreateWorkTemplateOptions();
}

function openCreateWorkDialog(plan = null) {
  if (state.busy) return;
  state.novelPlan = plan || state.novelPlan;
  const activePlan = state.novelPlan;
  const prefs = state.preferences || {};
  createWorkTagState.genres = (prefs.genres || []).slice(0, 1);
  createWorkTagState.tags = [];
  createWorkTagState.styles = (prefs.styles || []).slice(0, 2);
  for (const kind of ['genres', 'tags', 'styles']) renderCreateWorkTags(kind);
  for (const id of ['create-worldview', 'create-cheat', 'create-main-plot', 'create-characters',
    'create-synopsis', 'create-title', 'create-requirements']) {
    $(id).value = '';
  }
  $('create-chapters').value = String(prefs.typical_chapters || (activePlan?.id === 'short' ? 20 : 50));
  $('create-target-word-count').value = String(activePlan?.target || '');
  $('create-volume-ratio').value = '';
  $('create-work-error').hidden = true;
  $('create-work-submit').disabled = false;
  $('create-work-submit').textContent = '创建并进入向导';
  $('create-work-plan').hidden = !activePlan;
  $('create-work-plan').textContent = activePlan
    ? `预规划：${activePlan.title} · 目标 ${Number(activePlan.target).toLocaleString()} 字 · ${activePlan.range} · ${activePlan.tagline}`
    : '';
  $('create-work-form').hidden = false;
  $('creation-chat-root')?.remove();
  for (const kind of ['world', 'character', 'plot']) createWorkTemplateIds[kind].clear();
  createWorkDialog.showModal();
  void loadCreateWorkTemplateOptions();
}

function createWorkError(message) {
  $('create-work-error').textContent = message;
  $('create-work-error').hidden = false;
  notify(message, 'error', 3000);
}

async function aiHelpCreate(button) {
  const field = button.dataset.aiField;
  const textarea = $(`create-${field.replaceAll('_', '-')}`);
  if (!textarea) return;
  const original = button.textContent;
  button.disabled = true;
  button.textContent = 'AI 正在想…';
  try {
    const result = await post('/novel-assistant/creation-suggest', {
      field, form: createWorkDraft(), ...(state.modelChoice ? {model: state.modelChoice} : {})});
    const text = String(result.text || '').trim();
    if (!text) throw new Error('AI 没有返回可用内容');
    textarea.value = field === 'title' ? text
      : (textarea.value.trim() ? `${textarea.value.trim()}\n${text}` : text);
    textarea.dispatchEvent(new Event('input'));
  } catch (error) {
    notify(`AI帮写失败：${error.message}`, 'error');
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

async function submitCreateWork(event) {
  event.preventDefault();
  if (state.busy) return;
  const payload = createWorkDraft();
  const missing = [];
  if (!payload.genres.length) missing.push('小说题材');
  if (!payload.tags.length) missing.push('小说标签');
  if (!payload.styles.length) missing.push('文笔风格');
  if (!payload.title) missing.push('作品名称');
  if (missing.length) {
    createWorkError(`请先填写：${[...new Set(missing)].join('、')}`);
    return;
  }
  const submitting = $('create-work-submit');
  submitting.disabled = true;
  submitting.textContent = '正在创建…';
  try {
    const project = await api('/projects', {method: 'POST', data: {
      title: payload.title,
      genre: payload.genres.join('、'),
      setting: String(payload.worldview || '待在世界观向导中确认').slice(0, 500),
      tone: String(payload.styles.join('、') || '自然').slice(0, 200),
      target_length: payload.planning_type === 'short' ? '短篇'
        : payload.planning_type === 'long' ? '长篇' : '中长篇',
      target_word_count: payload.target_word_count || 0,
      volume_ratio: payload.volume_ratio || '',
      premise: payload.synopsis || payload.main_plot || payload.requirements || '',
      protagonist_goal: String(payload.requirements || '待在世界观向导中确定').slice(0, 500),
      protagonist_mode: payload.audience === 'female' ? 'single_female'
        : payload.audience === 'male' ? 'single_male' : 'dual',
    }});
    state.projects = [project, ...(state.projects || []).filter(item => item.id !== project.id)];
    createWorkDialog.close();
    state.novelPlan = null;
    notify('作品已创建，先完成世界观种子向导。');
    await openProject(project.id);
    await openWorkshop();
  } catch (error) {
    createWorkError(`创建失败：${error.message}`);
  } finally {
    submitting.disabled = false;
    submitting.textContent = '创建并进入向导';
  }
}

function openWorldTemplateDialog(initialTemplate = null, plan = null, options = {}) {
  if (state.busy) return;
  state.novelPlan = plan || null;
  worldTemplateDraft = {...(initialTemplate || {})};
  if (plan) worldTemplateDraft.target_word_count = plan.target;
  worldTemplateMode = 'progressive';
  worldTemplateAnalyzing = false;
  // 新开一次就作废上一次的选题拆解，避免结果落到新表单里。
  worldTemplateEnrichToken += 1;
  worldTemplateSource = options.source || '';
  $('novel-title').value = options.title || '';
  $('world-template-text').value = '';
  renderWorldTemplateDialog();
  worldTemplateDialog.showModal();
}

async function waitForTemplateJob(jobId) {
  while (true) {
    const detail = await api(`/generation-jobs/${jobId}`);
    if (detail.status === 'completed') return detail;
    if (detail.status === 'failed') {
      throw new Error(detail.error?.message || 'AI 世界观拆解失败，请重试');
    }
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
}

async function analyzeWorldTemplateText() {
  const text = $('world-template-text').value.trim();
  if (!text) { notify('请先粘贴完整的世界观文本。', 'error'); return; }
  worldTemplateAnalyzing = true;
  renderWorldTemplateDialog();
  try {
    const job = await post('/novel-assistant/world-template/parse/tasks', {
      text, ...(state.modelChoice ? {model: state.modelChoice} : {})});
    recordJob(job);
    notify('已提交任务中心，AI 正在分析世界观文本。');
    const detail = await waitForTemplateJob(job.id);
    const template = detail.result?.template;
    if (!template) throw new Error('AI 没有返回可用模板');
    worldTemplateDraft = {...template};
    worldTemplateMode = 'progressive';
    renderWorldTemplateDialog();
    notify('AI 已拆解到模板字段，请核对后生成小说。');
  } catch (error) {
    $('world-template-error').textContent = `拆解失败：${error.message}`;
    $('world-template-error').hidden = false;
  } finally {
    worldTemplateAnalyzing = false;
    renderWorldTemplateDialog();
  }
}

async function saveWorldTemplate() {
  const worldTemplateError = $('world-template-error');
  const showWorldTemplateError = (message) => {
    worldTemplateError.textContent = message;
    worldTemplateError.hidden = false;
    worldTemplateError.scrollIntoView({block: 'center'});
  };
  const missing = worldTemplateFieldDefs.filter(field => field.required && !String(worldTemplateDraft[field.name] ?? '').trim());
  if (missing.length) {
    document.querySelectorAll('#world-template-fields .input-invalid').forEach(node => node.classList.remove('input-invalid'));
    for (const field of missing) {
      const input = document.querySelector(`#world-template-fields [data-field="${field.name}"] input, #world-template-fields [data-field="${field.name}"] textarea`);
      if (input) input.classList.add('input-invalid');
    }
    const first = document.querySelector('#world-template-fields .input-invalid');
    if (first) first.focus();
    const message = '存在必填项内容缺失，请根据红色标识填写';
    showWorldTemplateError(message);
    notify(message, 'error', 5000);
    return;
  }
  const worldTemplate = Object.fromEntries(worldTemplateFieldDefs
    .map(field => [field.name, field.kind === 'number'
      ? Number(worldTemplateDraft[field.name] || 0) : String(worldTemplateDraft[field.name] ?? '').trim()])
    .filter(([name, value]) => name === 'target_word_count' ? Number(value) > 0 : Boolean(value)));
  const title = $('novel-title').value.trim();
  $('save-world-template').disabled = true;
  try {
    const job = await post('/novel-assistant/from-template/tasks', {
      world_template: worldTemplate,
      ...(title ? {title} : {}),
      ...(state.modelChoice ? {model: state.modelChoice} : {}),
    });
    worldTemplateDialog.close();
    state.novelPlan = null;
    recordJob(job);
    notify('已按世界观模板开始生成小说、世界观与男女主。');
  } catch (error) {
    showWorldTemplateError(`生成失败：${error.message}`);
  } finally {
    $('save-world-template').disabled = false;
  }
}

function worldGenerateDialog(world, initialInstruction = '') {
  const projectId = state.project.id;
  openAction({
    title: world ? '重写世界观' : '根据项目设定生成世界观',
    description: world
      ? `以《${state.project.title}》当前项目设定和世界观 v${world.version_no} 为基础重写，生成后保存为新的当前版本，旧版本保留。`
      : `根据《${state.project.title}》的题材、时代背景、基调、篇幅、全书预期字数和主角目标生成世界观。`,
    submit: world ? '后台重写并保存' : '后台生成并保存',
    fields: [{...noteField, label: '补充要求（可选）',
      value: initialInstruction,
      placeholder: '例如：加强世界规则与主角目标的冲突，补全地理与势力背景'}],
    useModel: true,
    taskPath: `/writing/projects/${projectId}/world/generate/tasks`,
  });
}

async function loadPreferences() {
  try {
    const data = await api('/account/preferences');
    state.preferences = data.preferences || null;
  } catch (error) {
    state.preferences = null;      // 偏好是锦上添花，读取失败不影响主流程
  }
}

function preferencesPanel() {
  const prefs = state.preferences;
  if (!prefs) return null;
  const rows = [['genres', '常用题材'], ['styles', '风格'], ['tones', '基调'], ['lengths', '篇幅'], ['dislikes', '避开']]
    .flatMap(([key, label]) => (prefs[key] || []).map(value => pill(`${label}：${value}`)));
  if (prefs.typical_chapters) rows.push(pill(`常用章数：${prefs.typical_chapters}`));
  return panel('创作偏好',
    rows.length ? element('div', {class: 'hero-meta'}, ...rows) : prose('还没有偏好，点「编辑偏好」添加。'),
    '手动设置与历史作品归纳合并；新建小说时会自动预填题材、风格和章数。',
    button('编辑偏好', preferencesDialog, 'secondary'));
}

const preferenceTextFields = [
  ['genres', '常用题材（每行一个）', '例如：都市悬疑\n民国'],
  ['styles', '风格（每行一个）', '例如：冷静克制\n白描'],
  ['tones', '基调（每行一个）', '例如：轻松\n沉重'],
  ['lengths', '篇幅（每行一个）', '例如：长篇\n短篇'],
  ['dislikes', '避开（每行一个）', '例如：穿越\n系统文'],
];

function splitPreferenceList(value) {
  return String(value || '').split(/[\n,，、;；]+/).map(item => item.trim()).filter(Boolean);
}

function preferencesDialog() {
  const prefs = state.preferences || {};
  const fields = preferenceTextFields.map(([name, label, placeholder]) => ({
    name, label, type: 'textarea', rows: 2, maxlength: 600,
    value: (prefs[name] || []).join('\n'), placeholder,
  }));
  fields.push({name: 'typical_chapters', label: '常用章数（可留空）', type: 'number', min: 0, max: 500,
    value: prefs.typical_chapters || ''});
  openAction({title: '编辑创作偏好',
    description: '只保存手动填写部分；历史作品归纳的题材/基调/篇幅会自动补在后面，不会被覆盖。留空表示清除该项。',
    submit: '保存偏好', fields,
    send: async data => {
      const payload = {};
      for (const [name] of preferenceTextFields) payload[name] = splitPreferenceList(data[name]);
      const chapters = Number(data.typical_chapters);
      payload.typical_chapters = chapters > 0 ? chapters : null;
      const result = await api('/account/preferences', {method: 'PATCH', data: payload});
      state.preferences = result.preferences || null;
      render();
      notify('偏好已保存。');
      return result;
    }});
}


const newNovelDraft = {
  title: '', genre: '', styles: '', tags: [], audience: 'neutral', perspective: 'third',
  words: '1000000', ratio: '343', requirements: '', worldNotes: '', characterNotes: '',
  outlineNotes: '', plotNotes: '', outlineMode: 'guided', characterMode: 'auto',
  adaptationMode: 'reconstruct',
};
const newNovelSelected = {world: new Set(), character: new Set(), plot: new Set(), faction: new Set()};
let newNovelWorldBorrow = {};
let newNovelTemplates = {world: [], character: [], plot: [], faction: []};
let newNovelLoading = false;
let newNovelTemplateError = '';
let newNovelDraftId = null;
let newNovelSaveBusy = false;
let newNovelAutoSaveTimer = null;
let newNovelFactionRoster = null;
let newNovelFactionBusy = false;
let newNovelFactionToken = 0;
let newNovelFactionError = '';
let newNovelFactionAudit = null;
let newNovelFactionAuditBusy = false;
let newNovelFactionAuditToken = 0;
let newNovelFactionAuditError = '';

async function loadNewNovelTemplates() {
  newNovelTemplateError = '';
  const [world, character, plot, faction] = await Promise.allSettled([
    api('/world-templates', {filters: {limit: 200}}),
    api('/character-templates', {filters: {limit: 200}}),
    api('/plot-templates', {filters: {limit: 200}}),
    api('/faction-templates', {filters: {limit: 200}}),
  ]);
  const pick = result => result.status === 'fulfilled' ? (result.value.items || []) : [];
  newNovelTemplates = {world: pick(world), character: pick(character), plot: pick(plot),
    faction: pick(faction)};
  const failed = [world, character, plot, faction].filter(result => result.status === 'rejected').length;
  if (failed) newNovelTemplateError = `有 ${failed} 类模板加载失败`;
}

async function reloadNewNovelTemplates() {
  if (newNovelLoading) return;
  newNovelLoading = true;
  newNovelTemplateError = '';
  render();
  try {
    await loadNewNovelTemplates();
  } finally {
    newNovelLoading = false;
    if (state.screen === 'new-novel') render();
  }
}

async function openNewNovelWorkbench() {
  state.screen = 'new-novel';
  const prefs = state.preferences || {};
  newNovelDraft.title = '';
  newNovelDraft.genre = (prefs.genres || [])[0] || '';
  newNovelDraft.styles = (prefs.styles || []).slice(0, 2).join('、');
  newNovelDraft.tags = [];
  newNovelDraft.audience = 'neutral';
  newNovelDraft.perspective = 'third';
  newNovelDraft.words = '1000000';
  newNovelDraft.ratio = '343';
  newNovelDraft.requirements = '';
  newNovelDraft.worldNotes = '';
  newNovelDraft.characterNotes = '';
  newNovelDraft.outlineNotes = '';
  newNovelDraft.plotNotes = '';
  newNovelDraft.outlineMode = 'guided';
  newNovelDraft.characterMode = 'auto';
  newNovelDraft.adaptationMode = 'reconstruct';
  if (newNovelAutoSaveTimer) { clearTimeout(newNovelAutoSaveTimer); newNovelAutoSaveTimer = null; }
  newNovelStage = 1;
  newNovelCompleted.clear();
  newNovelDraftId = null;
  newNovelSaveBusy = false;
  newNovelTemplateError = '';
  for (const kind of ['world', 'character', 'plot', 'faction']) newNovelSelected[kind].clear();
  newNovelWorldBorrow = {};
  for (const key of ['world', 'faction', 'character', 'plot']) {
    newNovelChat[key] = [];
    delete newNovelStageSummaries[key];
  }
  newNovelChatDraft = '';
  newNovelChatBusy = false;
  newNovelSummaryBusy = false;
  newNovelChatToken += 1;
  newNovelFactionRoster = null;
  newNovelFactionAudit = null;
  newNovelFactionBusy = false;
  newNovelFactionAuditBusy = false;
  newNovelFactionError = '';
  newNovelFactionAuditError = '';
  newNovelFactionToken += 1;
  newNovelFactionAuditToken += 1;
  newNovelRoster = null;
  newNovelOutlineFlow = null;
  newNovelOutlineAudit = null;
  newNovelPlotSkeleton = null;
  newNovelPlotSkeletonAudit = null;
  newNovelPlotSkeletonBusy = false;
  newNovelPlotSkeletonError = '';
  newNovelPlotSkeletonAuditBusy = false;
  newNovelPlotSkeletonAuditError = '';
  newNovelPlotSkeletonToken += 1;
  newNovelPlotSkeletonAuditToken += 1;
  resetNewNovelPlotSkeletonProcess();
  newNovelStage4Tab = 'skeleton';
  newNovelFlowVersion = 5;
  newNovelConstructionTab = 'world';
  newNovelLifecyclePlan = null;
  newNovelLifecycleBusy = false;
  newNovelLifecycleError = '';
  newNovelLifecycleToken += 1;
  newNovelCastPlan = null;
  newNovelCastPlanBusy = false;
  newNovelCastPlanError = '';
  newNovelCastPlanToken += 1;
  newNovelCastSection = 'factions';
  newNovelFactionPage = 1;
  newNovelCharacterPage = 1;
  newNovelConstructionPreparedKey = '';
  newNovelAutoTemplateKey = {faction: '', character: ''};
  newNovelProtagonistName = '';
  newNovelFlowStart = '';
  newNovelFlowEnd = '';
  newNovelRosterBusy = false;
  newNovelOutlineBusy = false;
  newNovelOutlineAuditBusy = false;
  newNovelRosterError = '';
  newNovelOutlineError = '';
  newNovelOutlineAuditError = '';
  newNovelRosterToken += 1;
  newNovelOutlineToken += 1;
  newNovelOutlineAuditToken += 1;
  newNovelTemplates = {world: [], character: [], plot: [], faction: []};
  newNovelLoading = true;
  render();
  requestAnimationFrame(() => {
    const box = document.querySelector('.new-novel-template-scroll');
    if (box) box.scrollTop = 0;
  });
  try {
    await loadNewNovelTemplates();
  } finally {
    newNovelLoading = false;
    if (state.screen === 'new-novel') {
      render();
      requestAnimationFrame(() => {
        const box = document.querySelector('.new-novel-template-scroll');
        if (box) box.scrollTop = 0;
      });
    }
  }
}

function newNovelField(label, control, hint = '') {
  return element('label', {class: 'control new-novel-field'},
    element('span', {class: 'new-novel-label'}, label), control,
    hint ? muted(hint) : null);
}

let newNovelStage = 1;
let newNovelFlowVersion = 5;
const newNovelCompleted = new Set();

const NEW_NOVEL_STAGES = [
  [1, '作品基础', '名称、题材、文风与字数'],
  [2, '阶段构造', '世界观与剧情模板 → 融合骨架 → 势力角色 → 生命周期'],
];

// 新建小说作品基础的类型与文风：按题材分组，第一项保留原默认值。
const NEW_NOVEL_GENRE_GROUPS = [
  {label: '玄幻', options: ['东方玄幻', '玄幻', '异世大陆', '异术超能', '远古神话', '高武世界', '转世重生', '西方玄幻', '玄幻脑洞']},
  {label: '奇幻', options: ['奇幻', '奇妙魔法', '魔法', '史诗奇幻', '诡秘', '异界', '神话', '剑与魔法', '领主种田']},
  {label: '武侠', options: ['武侠', '传统武侠', '江湖恩怨', '国术', '武侠幻想', '浪子异侠', '高武江湖']},
  {label: '仙侠', options: ['仙侠', '修真文明', '幻想修仙', '现代修真', '神话修真', '古典仙侠', '奇幻仙侠', '洪荒', '长生']},
  {label: '都市', options: ['都市', '都市生活', '都市异能', '青春校园', '娱乐明星', '商战职场', '官场沉浮', '神豪', '直播', '日常']},
  {label: '历史', options: ['历史', '架空历史', '历史传记', '穿越历史', '王朝争霸', '权谋朝堂', '历史演义']},
  {label: '军事', options: ['军事', '战争幻想', '谍战特工', '军旅生涯', '抗战烽火', '军事科技']},
  {label: '科幻', options: ['科幻', '星际文明', '赛博朋克', '机甲', '太空歌剧', '末世科幻', '科技修真', '时间循环']},
  {label: '悬疑', options: ['悬疑', '推理', '悬疑推理', '刑侦', '犯罪', '惊悚', '规则怪谈', '盗墓探险']},
  {label: '灵异', options: ['灵异', '怪谈', '恐怖', '民俗志怪', '异闻', '克苏鲁']},
  {label: '游戏', options: ['游戏', '网游', '电竞', '无限流', '副本', '游戏异界']},
  {label: '末世', options: ['末世', '末世求生', '废土', '丧尸', '天灾', '囤货基建']},
  {label: '言情', options: ['言情', '古言', '现言', '甜宠', '虐恋', '宫斗', '宅斗', '军婚', '年代文', '穿越言情', '重生言情', '女强', '青春言情']},
  {label: '轻小说', options: ['轻小说', '校园日常', '异世界', '恋爱喜剧', '奇幻冒险', '吐槽向']},
  {label: '抽象', options: ['抽象小说', '沙雕脑洞', '无厘头', '网络热梗']},
  {label: '其他', options: ['其他', '纯文学', '现实题材']},
];

const NEW_NOVEL_STYLE_GROUPS = [
  {label: '叙事质感', options: ['平实自然', '简洁明快', '冷峻克制', '细腻绵密', '华丽浓郁', '古风典雅', '质朴流畅', '文艺抒情', '电影镜头感', '现实写实']},
  {label: '情绪气质', options: ['热血爽快', '轻松幽默', '幽默风趣', '温情治愈', '轻松日常', '悬疑紧张', '黑暗压抑', '荒诞抽象', '浪漫唯美', '热血中二', '冷硬写实', '日常治愈']},
  {label: '节奏与题材感', options: ['史诗厚重', '慢热写实', '快节奏爽文', '网络热梗', '吐槽风', '小白风', '口语化自然', '简单明了', '豪放大气', '清新自然', '清水文风', '丧系幽默']},
];

function normalizeNewNovelStage(stage, flowVersion = 4) {
  const value = Number(stage) || 1;
  // 最终流程只有两个阶段：1 作品基础，2 阶段构造；旧草稿的 2/3/4 阶段统一落到阶段构造。
  return value <= 1 ? 1 : 2;
}

function normalizeNewNovelCompletedStage(stage, flowVersion = 4) {
  const value = Number(stage) || 1;
  return value === 1 ? 1 : null;
}

function newNovelStageDone(id, basicDone) {
  if (id === 1) return basicDone;
  return id === 2 ? newNovelConstructionReady() : false;
}

function newNovelTemplatePicker(kind, title) {
  const items = newNovelTemplates[kind] || [];
  const selected = newNovelSelected[kind];
  const names = items.filter(item => selected.has(String(item.id))).map(item => item.name);
  const loading = newNovelLoading;
  const failed = Boolean(newNovelTemplateError);
  const status = loading ? '正在加载模板…' : failed ? `模板加载失败：${newNovelTemplateError}`
    : names.length ? `已选：${names.join('、')}` : (items.length ? `共 ${items.length} 个，可多选；不选则按问询生成` : '暂无模板');
  const action = failed
    ? button('重新加载模板', () => void reloadNewNovelTemplates(), 'secondary', loading)
    : button(`选择${title}`, () => openNewNovelTemplatePicker(kind), 'secondary', loading);
  return element('div', {class: 'new-novel-picker-row'},
    element('div', {class: 'new-novel-picker-copy'}, element('strong', {}, title), muted(status)), action);
}

function newNovelTemplateButton(kind, title) {
  const items = newNovelTemplates[kind] || [];
  const names = items.filter(item => newNovelSelected[kind].has(String(item.id))).map(item => item.name);
  const loading = newNovelLoading;
  const failed = Boolean(newNovelTemplateError);
  const status = loading ? '正在加载模板…' : failed ? `模板加载失败：${newNovelTemplateError}`
    : names.length ? `已选：${names.join('、')}` : `共 ${items.length} 个 · 可多选 · 不选按问询生成`;
  const action = failed
    ? button('重新加载模板', () => void reloadNewNovelTemplates(), 'secondary', loading)
    : button(`选择${title}`, () => openNewNovelTemplatePicker(kind), 'secondary', loading);
  return element('div', {class: 'new-novel-stage-pick'}, muted(status), action);
}

function newNovelTemplateCompactPicker(kind, title) {
  const names = newNovelSelectedTemplateSnapshots(kind).map(item => item.name).filter(Boolean);
  const loading = newNovelLoading;
  const failed = Boolean(newNovelTemplateError);
  const label = loading ? '模板加载中…' : failed ? '模板加载失败'
    : kind === 'world' ? `${title}：${newNovelWorldLabel()}`
      : `${title}：${names.length ? `已选 ${names.length}/${newNovelTemplateLimit(kind)}` : '未选'}`;
  const control = failed
    ? button('重新加载模板', () => void reloadNewNovelTemplates(), 'secondary', loading)
    : button(label, () => openNewNovelTemplatePicker(kind), 'secondary', loading);
  control.classList.add('new-novel-template-compact');
  if (names.length) control.title = names.join('、');
  return control;
}

function newNovelPlotSelectionSummary() {
  const names = newNovelSelectedTemplateSnapshots('plot').map(item => item.name).filter(Boolean);
  return element('span', {class: 'muted', title: names.join('、')},
    names.length ? `剧情模板：已选 ${names.length} 个` : '剧情模板：未选择');
}

function newNovelStageBar(number, title, picker) {
  return element('div', {class: 'new-novel-stage-bar'},
    element('div', {class: 'new-novel-stage-bar-copy'},
      element('p', {class: 'eyebrow'}, `阶段 ${number} / ${NEW_NOVEL_STAGES.length}`),
      element('h3', {}, title)),
    picker);
}

function openNewNovelTemplatePicker(kind) {
  if (newNovelLoading) { notify('模板仍在加载，请稍候。', 'error'); return; }
  if (newNovelTemplateError) { notify('模板加载失败，请先重新加载模板。', 'error'); return; }
  const items = newNovelTemplates[kind] || [];
  if (!items.length) { notify('暂无可用模板。', 'error'); return; }
    const title = {world: '世界观模板', character: '角色模板', plot: '剧情模板', faction: '势力模板'}[kind] || '模板';
    let selected = new Set(newNovelSelected[kind]);
    if (kind !== 'world' && selected.size > newNovelTemplateLimit(kind)) {
    selected = new Set([...selected].slice(0, newNovelTemplateLimit(kind)));
  }
  const previous = new Set(newNovelSelected[kind]);
  let activeFilter = '全部';
  let query = '';
  const filters = ['全部', ...new Set(items.map(item =>
    (kind === 'character' ? characterTemplateRolePosition(item) : item.category)
      || item.template_type || item.faction_type || item.genre || '未分类'))];
  const list = element('div', {class: 'template-picker-list'});
  const detail = element('div', {class: 'template-picker-detail'});
  const search = element('input', {type: 'search', placeholder: '搜索模板名称、来源或简介'});
  const filterSelect = element('select', {class: 'template-picker-filter', 'aria-label': '筛选模板类别'},
    filters.map(value => element('option', {value}, value)));
  const worldFusionPanel = kind === 'world' ? element('div', {class: 'new-novel-world-fusion'}) : null;
  const worldBorrowDraft = new Map();

  const worldEntries = () => [...selected].map(id => {
    const item = items.find(entry => String(entry.id) === String(id));
    return item ? {id: String(id), item} : null;
  }).filter(Boolean);

  const ensureWorldBorrowDraft = () => {
    for (const entry of worldEntries().slice(1)) {
      if (worldBorrowDraft.has(entry.id)) continue;
      const current = (newNovelWorldBorrow[entry.id] || [])
        .filter(key => NEW_NOVEL_WORLD_DIMENSIONS.some(dimension => dimension.key === key));
      worldBorrowDraft.set(entry.id, current.length ? current : ['faction_ecology']);
    }
  };

  const renderWorldBorrow = () => {
    if (!worldFusionPanel) return;
    ensureWorldBorrowDraft();
    const entries = worldEntries();
    if (!entries.length) {
      worldFusionPanel.replaceChildren(muted('先勾选世界观模板；选择 2—3 个后可为辅助世界观设置借鉴维度。'));
      return;
    }
    const primary = entries[0];
    const rows = [
      element('div', {class: 'new-novel-world-fusion-head'},
        element('strong', {}, '世界融合'),
        muted('第一个选中的是主世界观（更换需取消后重选）；辅助世界观只按所选维度抽取，规则冲突一律以主世界观为准。')),
      element('div', {class: 'new-novel-world-fusion-row'},
        pill('主世界观'), element('strong', {}, primary.item.name || '未命名'),
        muted('决定时代、力量体系、境界、代价、禁区与力量上限。')),
    ];
    for (const entry of entries.slice(1)) {
      const dims = new Set(worldBorrowDraft.get(entry.id) || []);
      rows.push(element('div', {class: 'new-novel-world-fusion-row'},
        pill('辅助'), element('strong', {}, entry.item.name || '未命名'),
        element('div', {class: 'new-novel-world-dimensions'},
          ...NEW_NOVEL_WORLD_DIMENSIONS.map(dimension => {
            const box = element('input', {type: 'checkbox', checked: dims.has(dimension.key)});
            box.addEventListener('change', () => {
              const current = new Set(worldBorrowDraft.get(entry.id) || []);
              if (box.checked) current.add(dimension.key);
              else if (current.size <= 1) {
                box.checked = true;
                notify('辅助世界观至少保留一个借鉴维度。', 'error');
                return;
              } else current.delete(dimension.key);
              worldBorrowDraft.set(entry.id, [...current]);
            });
            return element('label', {class: 'new-novel-world-dim'}, box,
              element('span', {}, dimension.label));
          }))));
    }
    worldFusionPanel.replaceChildren(...rows);
  };

  const renderDetail = item => {
    const nodes = [
      element('div', {class: 'template-picker-detail-head'},
        element('strong', {}, item.name || '未命名模板'),
        (kind === 'character' ? pill(characterTemplateRolePosition(item))
          : (item.category ? pill(item.category) : item.template_type ? pill(item.template_type)
            : item.faction_type ? pill(item.faction_type) : null))),
      item.source ? muted(`来源：${item.source}`) : null,
      item.summary ? prose(item.summary) : null,
      item.core_concept ? prose(`核心概念：${item.core_concept}`) : null,
      item.genre ? muted(`题材：${item.genre}`) : null,
      item.role ? muted(`角色定位：${item.role}`) : null,
      kind === 'character' && item.role_functions?.length
        ? muted(`功能标签：${item.role_functions.join('、')}`) : null,
      kind === 'character' && typeof item.lead_candidate === 'boolean'
        ? muted(`可作主角：${item.lead_candidate ? '是' : '否'}`) : null,
      item.motivation ? muted(`动机：${item.motivation}`) : null,
      item.goal ? muted(`目标：${item.goal}`) : null,
      item.resources ? muted(`资源：${item.resources}`) : null,
      item.enemies ? muted(`敌人：${item.enemies}`) : null,
      item.power_core ? muted(`力量体系：${item.power_core}`) : null,
      item.costs ? muted(`代价：${item.costs}`) : null,
      item.analysis ? element('details', {class: 'template-picker-analysis', open: true},
        element('summary', {}, '结构分析'), prose(item.analysis)) : null,
      Array.isArray(item.nodes) && item.nodes.length ? element('div', {class: 'template-picker-nodes'},
        muted(`剧情节点（${item.nodes.length}）`),
        ...item.nodes.slice(0, 8).map(node => muted(`· ${node.title || node.summary || '未命名节点'}`))) : null,
    ];
    detail.replaceChildren(...nodes.filter(Boolean));
  };

  const renderList = () => {
    const keyword = query.trim();
    const visible = items.filter(item => {
      const filterValue = (kind === 'character' ? characterTemplateRolePosition(item) : item.category)
        || item.template_type || item.faction_type || item.genre || '未分类';
      const haystack = [item.name, item.source, item.summary, item.analysis, item.goal]
        .filter(Boolean).join(' ');
      return (activeFilter === '全部' || filterValue === activeFilter) &&
        (!keyword || haystack.includes(keyword));
    });
    if (!visible.length) {
      list.replaceChildren(muted('没有符合筛选条件的模板。'));
      return;
    }
    list.replaceChildren(...visible.map(item => {
      const box = element('input', {type: 'checkbox', checked: selected.has(String(item.id))});
      box.addEventListener('change', () => {
        if (box.checked && selected.size >= newNovelTemplateLimit(kind) && !selected.has(String(item.id))) {
          box.checked = false;
          notify(kind === 'character' ? '角色模板最多选择 30 个。'
            : `${title}最多选择 ${newNovelTemplateLimit(kind)} 个。`, 'error');
          return;
        }
        if (box.checked) selected.add(String(item.id));
        else selected.delete(String(item.id));
        if (worldFusionPanel) renderWorldBorrow();
      });
      return element('div', {class: 'template-picker-item', click: () => renderDetail(item)},
        box, element('span', {class: 'template-picker-name'}, item.name || '未命名模板'),
        item.source ? muted(item.source) : null);
    }));
    const first = items.find(item => selected.has(String(item.id))) || visible[0];
    if (first) renderDetail(first);
    if (worldFusionPanel) renderWorldBorrow();
  };

  search.addEventListener('input', () => { query = search.value; renderList(); });
  filterSelect.addEventListener('change', () => { activeFilter = filterSelect.value; renderList(); });
  const rightColumn = worldFusionPanel
    ? element('div', {class: 'template-picker-right'}, detail, worldFusionPanel)
    : detail;
  const layout = element('div', {class: 'template-picker-layout'},
    element('div', {class: 'template-picker-left'},
      element('div', {class: 'template-picker-toolbar'},
        element('div', {class: 'template-picker-search'}, search),
        filterSelect),
      list),
    rightColumn);
  renderList();

  openAction({
    title: `选择${title}`,
    description: kind === 'world'
      ? '左侧勾选，右侧查看详情；最多选 3 个，第一个为主世界观。辅助世界观的借鉴维度在右侧详情下方直接选择；模板只借鉴结构与功能，生成结果会改名改写。'
      : '左侧勾选，右侧查看详情；保存后回填当前阶段。模板只借鉴结构与功能，生成结果会改名改写。',
    submit: '保存选择',
    fields: [],
    wide: true,
    extra: layout,
    send: async () => {
      newNovelSelected[kind] = selected;
      if (kind === 'world') {
        ensureWorldBorrowDraft();
        newNovelWorldBorrow = Object.fromEntries([...selected].slice(1).map(id => [
          String(id),
          (worldBorrowDraft.get(String(id)) || ['faction_ecology'])
            .filter(key => NEW_NOVEL_WORLD_DIMENSIONS.some(dimension => dimension.key === key)),
        ]));
      }
      const changed = selected.size !== previous.size || [...selected].some(value => !previous.has(value));
      return {count: selected.size, changed};
    },
    success: receipt => { render(); scheduleNewNovelAutoSave(); return ''; },
    after: receipt => {
      if (receipt?.changed) refreshNewNovelStageChatForTemplate(kind);
    },
  });
  $('action-dialog').classList.add('template-picker-dialog');
}

function newNovelWorldTemplateReady() {
  const entries = newNovelSelectedWorldEntries();
  return entries.length >= 1 && entries.length <= newNovelTemplateLimit('world')
    && entries.slice(1).every(entry => (newNovelWorldBorrow[entry.id] || []).length > 0);
}

function newNovelFactionStageReady() {
  return newNovelWorldTemplateReady()
    && Boolean(newNovelFactionRoster && (newNovelFactionRoster.factions || []).length)
    && newNovelFactionAudit?.verdict === 'pass'
    && !newNovelFactionBusy && !newNovelFactionAuditBusy;
}

function newNovelCharacterStageReady() {
  const chosen = newNovelProtagonist();
  return Boolean(chosen && !newNovelRosterBusy);
}

function newNovelGoStage(next) {
  if (newNovelFlowVersion >= 5) {
    const missing = [];
    if (!newNovelDraft.title.trim()) missing.push('作品名称');
    if (!newNovelDraft.genre.trim()) missing.push('小说题材');
    if (!newNovelDraft.styles.trim()) missing.push('文风');
    const target = next >= 2 ? 2 : 1;
    if (target === 2 && missing.length) {
      notify(`请先补齐：${missing.join('、')}`, 'error');
      newNovelStage = 1;
      render();
      return;
    }
    if (target === 2 && newNovelStage !== 2) {
      if (!['world', 'skeleton', 'cast', 'lifecycle'].includes(newNovelConstructionTab)) {
        newNovelConstructionTab = 'world';
      }
    }
    newNovelStage = target;
    render();
    scheduleNewNovelAutoSave();
    return;
  }
  const missing = [];
  if (!newNovelDraft.title.trim()) missing.push('作品名称');
  if (!newNovelDraft.genre.trim()) missing.push('小说题材');
  if (!newNovelDraft.styles.trim()) missing.push('文风');
  const basicDone = missing.length === 0;
  const target = Math.max(1, Math.min(4, next));
  if (target > 1 && !basicDone) {
    notify(`请先补齐：${missing.join('、')}`, 'error');
    newNovelStage = 1;
    render();
    requestAnimationFrame(() => {
      const scroller = document.querySelectorAll('.new-novel-grid .new-novel-scroll')[1];
      if (scroller) scroller.scrollTop = 0;
      const title = document.querySelector('input[placeholder*="星星点灯"]');
      if (title) title.focus();
    });
    return;
  }
  if (target > newNovelStage && target >= 3 && !newNovelFactionStageReady()) {
    notify(newNovelWorldTemplateReady()
      ? '请先完成关键势力构造并通过势力体系检查。'
      : '请先在关键势力构造阶段选择主世界观，并为辅助世界观选择至少一个借鉴维度。', 'error');
    return;
  }
  if (target > newNovelStage && target >= 4 && !newNovelCharacterStageReady()) {
    notify('请先在关键角色构造阶段生成角色；系统会自动确定主角。', 'error');
    return;
  }
  if (target > newNovelStage && newNovelStage > 1) {
    newNovelCompleted.add(newNovelStage);
  }
  if (target === 4 && newNovelStage !== 4) {
    newNovelStage4Tab = newNovelOutlineFlow && !newNovelPlotSkeleton ? 'outline' : 'skeleton';
  }
  let autoCharacters = [];
  if (target === 3 && newNovelStage !== 3 && !newNovelSelected.character.size
      && !newNovelRoster && newNovelFactionStageReady()) {
    autoCharacters = autoPickNewNovelCharacterTemplates();
    if (autoCharacters.length) {
      newNovelSelected.character = new Set(autoCharacters.map(item => String(item.id)));
      newNovelAutoTemplateKey.character = newNovelAutoCharacterKey();
    }
  }
  newNovelStage = target;
  render();
  scheduleNewNovelAutoSave();
  if (autoCharacters.length) {
    notify(`已自动选取 ${autoCharacters.length} 个角色模板，正在生成角色图鉴…`, '', 3000);
    void refreshNewNovelCharacters();
  }
}

function newNovelProtagonistMode() {
  const mode = newNovelDraft.characterMode || 'auto';
  if (mode === 'dual' || mode === 'ensemble') return mode;
  if (mode === 'single') return newNovelDraft.audience === 'female' ? 'single_female' : 'single_male';
  return newNovelDraft.audience === 'female' ? 'single_female'
    : newNovelDraft.audience === 'male' ? 'single_male' : 'dual';
}

const newNovelChat = {world: [], faction: [], character: [], plot: []};
const newNovelStageSummaries = {};
let newNovelChatDraft = '';
let newNovelChatBusy = false;
let newNovelSummaryBusy = false;
let newNovelChatToken = 0;
let newNovelRoster = null;
let newNovelOutlineFlow = null;
let newNovelOutlineAudit = null;
let newNovelPlotSkeleton = null;
let newNovelPlotSkeletonAudit = null;
let newNovelPlotSkeletonBusy = false;
let newNovelPlotSkeletonError = '';
let newNovelPlotSkeletonToken = 0;
let newNovelPlotSkeletonProcess = {text: '', thinking: '', open: false};
let newNovelPlotSkeletonProcessTimer = 0;
let newNovelPlotSkeletonAuditBusy = false;
let newNovelPlotSkeletonAuditError = '';
let newNovelPlotSkeletonAuditToken = 0;
let newNovelStage4Tab = 'skeleton';
let newNovelConstructionTab = 'world';
let newNovelCastSection = 'factions';
let newNovelFactionPage = 1;
let newNovelCharacterPage = 1;
let newNovelLifecyclePlan = null;
let newNovelLifecycleBusy = false;
let newNovelLifecycleError = '';
let newNovelLifecycleToken = 0;
let newNovelCastPlan = null;
let newNovelCastPlanBusy = false;
let newNovelCastPlanError = '';
let newNovelCastPlanToken = 0;
let newNovelConstructionPreparedKey = '';
let newNovelAutoTemplateKey = {faction: '', character: ''};
let newNovelProtagonistName = '';
let newNovelFlowStart = '';
let newNovelFlowEnd = '';
let newNovelRosterBusy = false;
let newNovelRosterToken = 0;
let newNovelRosterError = '';
let newNovelOutlineBusy = false;
let newNovelOutlineToken = 0;
let newNovelOutlineError = '';
let newNovelOutlineAuditBusy = false;
let newNovelOutlineAuditToken = 0;
let newNovelOutlineAuditError = '';

function clearNewNovelOutlineAudit() {
  newNovelOutlineAudit = null;
  newNovelOutlineAuditBusy = false;
  newNovelOutlineAuditError = '';
  newNovelOutlineAuditToken += 1;
}

function clearNewNovelPlotSkeletonAudit() {
  newNovelPlotSkeletonAudit = null;
  newNovelPlotSkeletonAuditBusy = false;
  newNovelPlotSkeletonAuditError = '';
  newNovelPlotSkeletonAuditToken += 1;
}

function clearNewNovelPlotSkeleton() {
  newNovelPlotSkeleton = null;
  clearNewNovelPlotSkeletonAudit();
  newNovelPlotSkeletonBusy = false;
  newNovelPlotSkeletonError = '';
  newNovelPlotSkeletonToken += 1;
  resetNewNovelPlotSkeletonProcess();
  newNovelStage4Tab = 'skeleton';
}

function resetNewNovelPlotSkeletonProcess() {
  newNovelPlotSkeletonProcess = {text: '', thinking: '', open: false};
  if (newNovelPlotSkeletonProcessTimer) {
    clearTimeout(newNovelPlotSkeletonProcessTimer);
    newNovelPlotSkeletonProcessTimer = 0;
  }
}

function scheduleNewNovelPlotSkeletonRender() {
  if (newNovelPlotSkeletonProcessTimer) return;
  newNovelPlotSkeletonProcessTimer = setTimeout(() => {
    newNovelPlotSkeletonProcessTimer = 0;
    if (state.screen === 'new-novel') render();
  }, 120);
}

function newNovelPlotSkeletonReasoning() {
  return newNovelPlotSkeletonProcess.thinking || '';
}

function newNovelPlotSkeletonStreamOutput(label = '模型输出') {
  const process = newNovelPlotSkeletonProcess;
  const thinking = newNovelPlotSkeletonReasoning();
  return element('div', {class: 'new-novel-skeleton-process-output'},
    element('div', {class: 'new-novel-skeleton-process-label'}, label),
    thinking ? element('details', {class: 'new-novel-skeleton-thinking',
      open: Boolean(newNovelPlotSkeletonBusy)},
      element('summary', {}, '思考过程'),
      element('pre', {class: 'new-novel-skeleton-process-text'}, thinking)) : null,
    element('pre', {class: 'new-novel-skeleton-process-text'},
      process.text || '正在等待模型输出…'));
}

function newNovelPlotSkeletonProcessPanel() {
  if (!newNovelPlotSkeletonProcess.open) return null;
  return element('section', {class: 'new-novel-skeleton-process'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, '骨架融合过程'),
        muted('模型原始输出与思考过程；仅用于查看，不改变当前骨架。')),
      actions(button('收起', () => {
        newNovelPlotSkeletonProcess.open = false;
        render();
      }, 'secondary'))),
    newNovelPlotSkeletonStreamOutput('最终模型输出'));
}

function newNovelPlotSkeletonPassed() {
  if (!newNovelPlotSkeleton || !newNovelPlotSkeletonAudit
      || newNovelPlotSkeletonAudit.verdict !== 'pass') return false;
  const verdicts = newNovelPlotSkeletonAudit.phase_verdicts || {};
  return ['前期', '中期', '后期'].every(phase => verdicts[phase] !== 'needs_revision');
}

function newNovelSkeletonGateSatisfied() {
  // 旧草稿可能只有 outline_flow；新流程必须先通过三阶段骨架验证。
  return newNovelPlotSkeletonPassed()
    || (!newNovelPlotSkeleton && Boolean(newNovelOutlineFlow));
}

const NEW_NOVEL_TEMPLATE_FIELDS = {
  world: ['name', 'source', 'genre', 'era', 'main_regions', 'civilization_level', 'core_concept',
    'special_feature', 'allowed', 'forbidden', 'power_core', 'use_conditions', 'costs',
    'failure_consequences', 'countermeasures', 'summary', 'analysis'],
  character: ['name', 'source', 'genre', 'category', 'role_position', 'role_functions', 'lead_candidate',
    'archetype', 'summary', 'motivation', 'conflict'],
  plot: ['name', 'source', 'genre', 'template_type', 'summary', 'initiation', 'progression',
    'conflict_construction', 'foreshadowing', 'connections', 'ending',
    'plot_scope', 'plot_functions', 'applicable_stages', 'conflict_scale',
    'expected_words_min', 'expected_words_max', 'expected_words_basis',
    'faction_analysis', 'cast_analysis', 'usage_advice', 'analysis'],
  faction: ['name', 'source', 'genre', 'faction_type', 'summary', 'goal', 'doctrine', 'resources',
    'territory', 'conflict', 'alignment', 'behavior'],
};

function newNovelSelectedTemplateSnapshots(key) {
  const limit = newNovelTemplateLimit(key);
  return [...newNovelSelected[key]].map(value =>
    (newNovelTemplates[key] || []).find(item => String(item.id) === value))
    .filter(Boolean).slice(0, limit).map(item => newNovelTemplateSnapshot(key, item));
}

function newNovelTemplateSnapshot(kind, item) {
  const fields = NEW_NOVEL_TEMPLATE_FIELDS[kind] || ['name', 'summary'];
  const maxLength = kind === 'character' ? 220 : kind === 'faction' ? 300 : kind === 'plot' ? 1200 : 800;
  const snapshot = {};
  for (const field of fields) {
    const value = item[field];
    if (Array.isArray(value)) {
      const text = value.map(entry => entry && typeof entry === 'object'
        ? [entry.name, entry.role, entry.goal, entry.function, entry.plot_use].filter(Boolean).join('／')
        : String(entry)).filter(Boolean).join('；');
      if (text) snapshot[field] = text.slice(0, maxLength);
    } else if (value && typeof value === 'object') {
      const groups = Array.isArray(value.groups) ? value.groups : [];
      const text = [
        value.summary || '',
        ...groups.map(group => [group.role, group.count ? `${group.count}人` : '',
          group.function ? `作用：${group.function}` : '',
          group.plot_use ? `使用：${group.plot_use}` : ''].filter(Boolean).join('，')),
      ].filter(Boolean).join('；');
      if (text) snapshot[field] = text.slice(0, maxLength);
    } else if (value) {
      snapshot[field] = String(value).slice(0, maxLength);
    }
  }
  return snapshot;
}

const NEW_NOVEL_WORLD_DIMENSIONS = [
  {key: 'geography', label: '地理结构'},
  {key: 'faction_ecology', label: '势力生态'},
  {key: 'culture', label: '社会风俗'},
  {key: 'history', label: '历史传说'},
  {key: 'conflict_theme', label: '冲突母题'},
  {key: 'power_cost', label: '力量代价'},
];

function newNovelSelectedWorldEntries() {
  const limit = newNovelTemplateLimit('world');
  return [...newNovelSelected.world].map(value => {
    const item = (newNovelTemplates.world || []).find(entry => String(entry.id) === String(value));
    return item ? {id: String(value), snapshot: newNovelTemplateSnapshot('world', item)} : null;
  }).filter(Boolean).slice(0, limit);
}

function ensureNewNovelWorldBorrowDefaults() {
  const entries = newNovelSelectedWorldEntries();
  const next = {};
  for (const entry of entries.slice(1)) {
    const current = (newNovelWorldBorrow[entry.id] || [])
      .filter(key => NEW_NOVEL_WORLD_DIMENSIONS.some(dimension => dimension.key === key));
    next[entry.id] = current.length ? current : ['faction_ecology'];
  }
  newNovelWorldBorrow = next;
}

function newNovelWorldLabel() {
  const entries = newNovelSelectedWorldEntries();
  if (!entries.length) return '未选择';
  const primary = entries[0].snapshot.name || '未命名';
  return entries.length > 1 ? `${primary} + ${entries.length - 1} 辅助` : primary;
}

function newNovelTemplateLimit(kind) {
  return kind === 'world' ? 3 : kind === 'plot' ? 12 : kind === 'faction' ? 12 : 30;
}

function newNovelSourceSeries(value) {
  return String(value || '').trim()
    .replace(/[《》〈〉【】「」『』"'"']/g, '')
    .replace(/[（(].*?[)）]/g, '')
    .replace(/(世界观|世界|剧情|角色|势力|模板|分析)/g, '')
    .replace(/[\s·•\/\\_\-—]/g, '')
    .toLowerCase();
}

function newNovelWorldSeries() {
  return new Set(newNovelSelectedWorldEntries()
    .map(entry => newNovelSourceSeries(entry.snapshot.source))
    .filter(Boolean));
}

function newNovelWorldNameTerms() {
  const terms = new Set();
  for (const entry of newNovelSelectedWorldEntries()) {
    const name = String(entry.snapshot.name || '').replace(/\s+/g, '');
    for (let index = 0; index < name.length - 1; index += 1) {
      const term = name.slice(index, index + 2);
      if (!/[，。、,.\/·（）()]/.test(term)) terms.add(term);
    }
  }
  return terms;
}

function newNovelSkeletonTerms() {
  const terms = new Set();
  for (const phase of newNovelPlotSkeleton?.phases || []) {
    for (const node of phase.nodes || []) {
      const text = [node.title, node.summary, node.goal, node.obstacle, node.cost,
        node.relationship_change, node.foreshadowing,
        ...(Array.isArray(node.characters) ? node.characters : []),
        ...(Array.isArray(node.factions) ? node.factions : [])].filter(Boolean).join(' ');
      for (let index = 0; index < text.length - 1; index += 1) {
        const term = text.slice(index, index + 2);
        if (!/[，。、,.\/·（）()\s]/.test(term)) terms.add(term);
      }
    }
  }
  return terms;
}

function newNovelTemplateRelevance(item, worldSeries, worldTerms) {
  const source = newNovelSourceSeries(item.source);
  let score = 0;
  if (source && worldSeries.has(source)) score += 10;
  const text = [item.name, item.source, item.summary, item.core_concept, item.goal,
    item.motivation, ...(Array.isArray(item.factions) ? item.factions : [item.factions])]
    .filter(Boolean).join(' ');
  let overlap = 0;
  for (const term of worldTerms) {
    if (text.includes(term)) overlap += 1;
  }
  score += Math.min(3, overlap) * 2;
  const genre = String(item.genre || '');
  const wanted = String(newNovelDraft.genre || '');
  if (genre && wanted && (genre.includes(wanted) || wanted.includes(genre))) score += 2;
  return score;
}

function autoPickNewNovelFactionTemplates() {
  if (newNovelLoading || !newNovelWorldTemplateReady() || !(newNovelTemplates.faction || []).length) return [];
  const worldSeries = newNovelWorldSeries();
  const worldTerms = new Set([...newNovelWorldNameTerms(), ...newNovelSkeletonTerms()]);
  return (newNovelTemplates.faction || [])
    .map(item => ({item, score: newNovelTemplateRelevance(item, worldSeries, worldTerms)}))
    .filter(entry => entry.score > 0)
    .sort((left, right) => right.score - left.score
      || Number(right.item.id) - Number(left.item.id))
    .slice(0, Math.min(4, newNovelTemplateLimit('faction')))
    .map(entry => entry.item);
}

function autoPickNewNovelCharacterTemplates() {
  if (newNovelLoading || !(newNovelTemplates.character || []).length) return [];
  const worldSeries = newNovelWorldSeries();
  const worldTerms = new Set([...newNovelWorldNameTerms(), ...newNovelSkeletonTerms()]);
  const factionNames = new Set([
    ...newNovelSelectedTemplateSnapshots('faction').map(item => item.name),
    ...newNovelFactions().map(item => item.name),
  ].filter(Boolean));
  const ranked = (newNovelTemplates.character || [])
    .map(item => {
      const itemFactions = Array.isArray(item.factions) ? item.factions : [item.factions];
      let score = newNovelTemplateRelevance(item, worldSeries, worldTerms);
      if (itemFactions.some(name => factionNames.has(String(name || '')))) score += 10;
      if (item.lead_candidate || item.role_position === '主角') score += 3;
      return {item, score};
    })
    .filter(entry => entry.score > 0)
    .sort((left, right) => right.score - left.score
      || Number(right.item.id) - Number(left.item.id))
    .slice(0, Math.min(6, newNovelTemplateLimit('character')))
    .map(entry => entry.item);
  if (ranked.length) return ranked;
  return (newNovelTemplates.character || [])
    .filter(item => item.lead_candidate || item.role_position === '主角')
    .slice(0, Math.min(6, newNovelTemplateLimit('character')));
}

function autoSelectNewNovelFactionTemplates() {
  if (!newNovelPlotSkeletonPassed()) {
    notify('请先生成并通过融合骨架验证，再由 AI 选择势力与角色。', 'error');
    return false;
  }
  if (!newNovelCastPlan) {
    notify('正在让 AI 根据融合骨架分析并选择势力与角色…', '', 3000);
    void refreshNewNovelCastPlan({thenPrepare: true});
    return true;
  }
  applyNewNovelCastPlanTemplates(newNovelCastPlan);
  notify(`已按 AI 选角计划选取 ${newNovelCastPlan.faction_templates?.length || 0} 个势力模板。`, '', 3000);
  scheduleNewNovelAutoSave();
  if (newNovelWorldTemplateReady()) void refreshNewNovelFactions({preserveSkeleton: newNovelFlowVersion >= 5});
  else render();
  return true;
}

function autoSelectNewNovelCharacterTemplates() {
  if (!newNovelPlotSkeletonPassed()) {
    notify('请先生成并通过融合骨架验证，再由 AI 选择势力与角色。', 'error');
    return false;
  }
  if (!newNovelCastPlan) {
    notify('正在让 AI 根据融合骨架分析并选择势力与角色…', '', 3000);
    void refreshNewNovelCastPlan({thenPrepare: true});
    return true;
  }
  if (!newNovelFactionStageReady()) {
    notify('AI 选角计划已生成，请先生成势力并通过势力体系检查。', 'error');
    return false;
  }
  applyNewNovelCastPlanTemplates(newNovelCastPlan);
  notify(`已按 AI 选角计划选取 ${newNovelCastPlan.character_templates?.length || 0} 个角色模板。`, '', 3000);
  scheduleNewNovelAutoSave();
  void refreshNewNovelCharacters({preserveSkeleton: newNovelFlowVersion >= 5});
  return true;
}

function newNovelAutoFactionKey() {
  return [[...newNovelSelected.world].join(','), newNovelDraft.genre].join('|');
}

function newNovelAutoCharacterKey() {
  return [
    newNovelAutoFactionKey(),
    newNovelFactions().map(item => item.name).join(','),
    [...newNovelSelected.faction].join(','),
  ].join('|');
}

function newNovelSameSourceGroups() {
  const groups = new Map();
  for (const kind of ['world', 'faction', 'character', 'plot']) {
    for (const item of newNovelSelectedTemplateSnapshots(kind)) {
      const source = String(item.source || '').trim();
      if (!source) continue;
      const key = source.replace(/[《》\s]/g, '');
      if (!groups.has(key)) {
        groups.set(key, {source: source.replace(/^《|》$/g, ''), count: 0, names: []});
      }
      const group = groups.get(key);
      group.count += 1;
      if (item.name) group.names.push(item.name);
    }
  }
  return [...groups.values()].filter(group => group.count >= 2)
    .sort((left, right) => right.count - left.count);
}

function newNovelSameSourceWarning() {
  const groups = newNovelSameSourceGroups();
  if (!groups.length) return null;
  const top = groups[0];
  return element('div', {class: 'new-novel-source-warning'},
    `同源模板 ${top.count} 个：${top.source}（${top.names.slice(0, 4).join('、')}`
    + `${top.names.length > 4 ? ' 等' : ''}）。同源参考过多会放大原著结构复刻风险，`
    + '建议减少同源辅助世界观，或保持「重构」改编强度。');
}

function newNovelOutlineTemplatesReady() {
  return newNovelWorldTemplateReady()
    && newNovelSelectedTemplateSnapshots('plot').length >= 1;
}

function newNovelWorkPayload(key) {
  const worldEntries = newNovelSelectedWorldEntries();
  const worldTemplates = worldEntries.slice(0, 1).map(entry => entry.snapshot);
  const auxiliaryWorldTemplates = worldEntries.slice(1).map(entry => ({
    ...entry.snapshot,
    borrow_dimensions: [...(newNovelWorldBorrow[entry.id] || ['faction_ecology'])],
  }));
  const factionTemplates = newNovelSelectedTemplateSnapshots('faction');
  const characterTemplates = newNovelSelectedTemplateSnapshots('character');
  const plotTemplates = newNovelSelectedTemplateSnapshots('plot');
  const templates = key === 'character' ? characterTemplates
    : (key === 'faction' || key === 'world') ? worldTemplates : [];
  const currentFactions = newNovelFactionRoster?.factions || [];
  const useConstructedFactions = key === 'character' || key === 'world';
  const factionNames = useConstructedFactions
    ? currentFactions.map(item => item.name).filter(Boolean)
    : factionTemplates.map(item => item.name).filter(Boolean);
  const passedFactionTemplates = useConstructedFactions ? [] : factionTemplates;
  const protagonist = (newNovelRoster?.characters || []).find(item => item.name === newNovelProtagonistName) || null;
  return {
    title: newNovelDraft.title,
    genre: newNovelDraft.genre,
    styles: newNovelDraft.styles,
    tags: [...(newNovelDraft.tags || [])],
    audience: newNovelDraft.audience,
    perspective: newNovelDraft.perspective,
    words: newNovelDraft.words,
    ratio: newNovelDraft.ratio,
    outline_mode: newNovelDraft.outlineMode,
    outline_notes: newNovelDraft.outlineNotes,
    requirements: newNovelDraft.requirements,
    adaptation_mode: newNovelDraft.adaptationMode || 'reconstruct',
    selected_names: templates.map(item => item.name).filter(Boolean),
    selected_templates: templates,
    auxiliary_world_templates: auxiliaryWorldTemplates,
    plot_names: plotTemplates.map(item => item.name).filter(Boolean),
    plot_templates: plotTemplates,
    faction_names: factionNames,
    faction_templates: passedFactionTemplates,
    protagonist,
    characters: newNovelRoster?.characters || [],
    factions: currentFactions,
    start: newNovelFlowStart,
    end: newNovelFlowEnd,
    plot_skeleton: newNovelPlotSkeleton,
    lifecycle_plan: newNovelLifecyclePlan,
    ...(state.modelChoice ? {model: state.modelChoice} : {}),
  };
}

function newNovelStagePayload(key, messages) {
  const payload = newNovelWorkPayload(key);
  return {
    ...payload,
    stage: key,
    messages,
    ...(key === 'character' ? {roster_mode: 'characters_only'} : {}),
  };
}

function newNovelSelectedCharacterTemplates() {
  return [...newNovelSelected.character].map(value =>
    (newNovelTemplates.character || []).find(item => String(item.id) === String(value))).filter(Boolean);
}

function newNovelProtagonistTemplateSelected() {
  return newNovelSelectedCharacterTemplates().length > 0;
}

function newNovelCharacterTemplateRole(character) {
  if (character?.template_role_position) return character.template_role_position;
  if (character?.template_category) {
    return {'主角': '主角', '女主': '核心角色', '反派': '核心角色', '配角': '配角', '其他': '背景群像'}[character.template_category]
      || character.template_category;
  }
  const template = newNovelSelectedCharacterTemplates().find(item => item.name === character?.template_source);
  return template ? characterTemplateRolePosition(template) : '';
}

function newNovelCharacterCanBeProtagonist(character) {
  if (typeof character?.is_protagonist === 'boolean') return character.is_protagonist;
  if (typeof character?.can_be_protagonist === 'boolean') return character.can_be_protagonist;
  const template = newNovelSelectedCharacterTemplates().find(item => item.name === character?.template_source);
  return template ? newNovelProtagonistTemplateSelectedFor(template) : false;
}

function newNovelProtagonistTemplateSelectedFor(template) {
  if (typeof template?.lead_candidate === 'boolean') return template.lead_candidate;
  if (template?.role_position) return template.role_position === '主角';
  return String(template?.category || '').trim() === '主角';
}

function newNovelProtagonist() {
  const characters = newNovelRoster?.characters || [];
  const byName = characters.find(item => item.name === newNovelProtagonistName);
  return byName && newNovelCharacterCanBeProtagonist(byName) ? byName
    : (characters.find(item => item.is_protagonist)
      || characters.find(item => newNovelCharacterCanBeProtagonist(item))
      || null);
}

function newNovelFactions() {
  return newNovelFactionRoster?.factions || [];
}

function clearNewNovelDependentStages(options = {}) {
  newNovelRoster = null;
  newNovelAutoTemplateKey.character = '';
  newNovelProtagonistName = '';
  newNovelOutlineFlow = null;
  newNovelLifecyclePlan = null;
  newNovelLifecycleBusy = false;
  newNovelLifecycleError = '';
  newNovelLifecycleToken += 1;
  if (!options.preserveSkeleton) clearNewNovelPlotSkeleton();
  clearNewNovelOutlineAudit();
  delete newNovelStageSummaries.character;
  delete newNovelStageSummaries.world;
  newNovelCompleted.delete(3);
  newNovelCompleted.delete(4);
  newNovelRosterBusy = false;
  newNovelRosterError = '';
  newNovelOutlineBusy = false;
  newNovelOutlineError = '';
  newNovelRosterToken += 1;
  newNovelOutlineToken += 1;
}

async function refreshNewNovelFactions(options = {}) {
  if (newNovelLoading || !newNovelWorldTemplateReady()) return;
  const requestToken = ++newNovelFactionToken;
  newNovelFactionBusy = true;
  newNovelFactionError = '';
  newNovelFactionAudit = null;
  newNovelFactionAuditError = '';
  newNovelFactionAuditBusy = false;
  newNovelFactionAuditToken += 1;
  newNovelCompleted.delete(2);
  clearNewNovelDependentStages({preserveSkeleton: Boolean(options.preserveSkeleton)});
  newNovelLifecyclePlan = null;
  render();
  let audit = false;
  try {
    const messages = newNovelChat.faction.length ? newNovelChat.faction : [{
      role: 'user', content: '请根据已选世界观模板、势力模板与作品基础生成关键势力。',
    }];
    const data = await post('/novel-assistant/faction-roster', newNovelStagePayload('faction', messages));
    if (requestToken !== newNovelFactionToken) return;
    newNovelFactionRoster = {
      factions: Array.isArray(data.factions) ? data.factions : [],
      summary: data.summary || '',
      key_points: Array.isArray(data.key_points) ? data.key_points : [],
    };
    newNovelStageSummaries.faction = {
      summary: newNovelFactionRoster.summary,
      key_points: [...newNovelFactionRoster.key_points],
    };
    audit = true;
  } catch (error) {
    if (requestToken !== newNovelFactionToken) return;
    newNovelFactionError = error.message;
    notify(`关键势力生成失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelFactionToken) {
      newNovelFactionBusy = false;
      render();
      scheduleNewNovelAutoSave();
      if (audit && options.autoAudit !== false) void refreshNewNovelFactionAudit();
    }
  }
}

async function refreshNewNovelFactionAudit() {
  if (newNovelLoading || !newNovelWorldTemplateReady() || !newNovelFactions().length) return;
  const requestToken = ++newNovelFactionAuditToken;
  newNovelFactionAuditBusy = true;
  newNovelFactionAuditError = '';
  newNovelFactionAudit = null;
  newNovelCompleted.delete(2);
  render();
  try {
    const data = await post('/novel-assistant/faction-audit', newNovelWorkPayload('faction'));
    if (requestToken !== newNovelFactionAuditToken) return;
    newNovelFactionAudit = data;
    if (data.verdict === 'pass') newNovelCompleted.add(2);
    else newNovelCompleted.delete(2);
  } catch (error) {
    if (requestToken !== newNovelFactionAuditToken) return;
    newNovelFactionAudit = null;
    newNovelFactionAuditError = error.message;
    notify(`势力体系检查失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelFactionAuditToken) {
      newNovelFactionAuditBusy = false;
      render();
      scheduleNewNovelAutoSave();
    }
  }
}

async function refreshNewNovelCharacters(options = {}) {
  if (newNovelLoading) return;
  if (!newNovelFactionStageReady()) {
    newNovelRosterError = newNovelWorldTemplateReady()
      ? '请先完成关键势力构造并通过势力体系检查。'
      : '请先在关键势力构造阶段选择主世界观，并为辅助世界观选择至少一个借鉴维度。';
    render();
    return;
  }
  const requestToken = ++newNovelRosterToken;
  newNovelRosterBusy = true;
  newNovelRosterError = '';
  newNovelLifecyclePlan = null;
  newNovelLifecycleError = '';
  newNovelCompleted.delete(3);
  render();
  try {
    const messages = newNovelChat.character.length ? newNovelChat.character : [{
      role: 'user', content: '请根据已选角色模板、已完成的关键势力与作品基础生成关键角色图鉴。',
    }];
    const data = await post('/novel-assistant/character-roster', newNovelStagePayload('character', messages));
    if (requestToken !== newNovelRosterToken) return;
    newNovelRoster = {
      characters: Array.isArray(data.characters) ? data.characters : [],
      summary: data.summary || '',
      key_points: Array.isArray(data.key_points) ? data.key_points : [],
    };
    const chosen = newNovelRoster.characters.find(item => item.is_protagonist)
      || newNovelRoster.characters.find(item => newNovelCharacterCanBeProtagonist(item))
      || newNovelRoster.characters[0];
    newNovelProtagonistName = chosen?.name || '';
    newNovelStageSummaries.character = {
      summary: newNovelRoster.summary,
      key_points: [...newNovelRoster.key_points],
    };
    if (newNovelProtagonistName) newNovelCompleted.add(3);
    newNovelChat.world = [];
    newNovelOutlineFlow = null;
    if (!options.preserveSkeleton) clearNewNovelPlotSkeleton();
    clearNewNovelOutlineAudit();
    if (!options.preserveSkeleton) delete newNovelStageSummaries.world;
    newNovelCompleted.delete(4);
  } catch (error) {
    if (requestToken !== newNovelRosterToken) return;
    newNovelRosterError = error.message;
    notify(`关键角色生成失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelRosterToken) {
      newNovelRosterBusy = false;
      render();
      scheduleNewNovelAutoSave();
    }
  }
}

async function refreshNewNovelOutlineFlow() {
  if (newNovelLoading) return;
    if (!newNovelProtagonistName || !(newNovelRoster?.characters || []).length) {
    newNovelOutlineError = '请先在关键角色构造阶段生成角色。';
    render();
    return;
  }
  if (!newNovelOutlineTemplatesReady()) {
    newNovelOutlineError = '';
    return;
  }
  if (!newNovelSkeletonGateSatisfied()) {
    newNovelOutlineError = '请先完成并通过前期/中期/后期三阶段剧情骨架验证。';
    render();
    return;
  }
  const requestToken = ++newNovelOutlineToken;
  newNovelOutlineBusy = true;
  newNovelOutlineError = '';
  newNovelOutlineAudit = null;
  newNovelOutlineAuditError = '';
  newNovelOutlineAuditBusy = false;
  newNovelOutlineAuditToken += 1;
  newNovelCompleted.delete(4);
  render();
  try {
    const messages = newNovelChat.world.length ? newNovelChat.world : [{
    role: 'user', content: '请根据已选世界观/剧情模板、主角、关键势力与角色图鉴生成从开始到结束的完整大纲流程图。',
    }];
    const data = await post('/novel-assistant/outline-flow', newNovelStagePayload('world', messages));
    if (requestToken !== newNovelOutlineToken) return;
    newNovelOutlineFlow = data;
    newNovelStageSummaries.world = {
      summary: data.summary || '',
      key_points: Array.isArray(data.key_points) ? data.key_points : [],
    };
  } catch (error) {
    if (requestToken !== newNovelOutlineToken) return;
    newNovelOutlineError = error.message;
    notify(`完整大纲流程图生成失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelOutlineToken) {
      newNovelOutlineBusy = false;
      render();
      scheduleNewNovelAutoSave();
    }
  }
}

async function refreshNewNovelOutlineAudit() {
  if (newNovelLoading || !newNovelOutlineFlow) return;
  const requestToken = ++newNovelOutlineAuditToken;
  newNovelOutlineAuditBusy = true;
  newNovelOutlineAuditError = '';
  newNovelOutlineAudit = null;
  newNovelCompleted.delete(4);
  render();
  try {
    const payload = {
      ...newNovelWorkPayload('world'),
      outline_flow: newNovelOutlineFlow,
      reference_templates: newNovelOutlineReferenceTemplates(),
    };
    const data = await post('/novel-assistant/outline-audit', payload);
    if (requestToken !== newNovelOutlineAuditToken) return;
    newNovelOutlineAudit = data;
    if (data.verdict === 'pass') newNovelCompleted.add(4);
    else newNovelCompleted.delete(4);
  } catch (error) {
    if (requestToken !== newNovelOutlineAuditToken) return;
    newNovelOutlineAudit = null;
    newNovelOutlineAuditError = error.message;
    notify(`大纲结构审查失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelOutlineAuditToken) {
      newNovelOutlineAuditBusy = false;
      render();
      scheduleNewNovelAutoSave();
    }
  }
}

function newNovelPlotSkeletonPhaseVerdict(phase) {
  const audit = newNovelPlotSkeletonAudit;
  if (!audit) return '';
  const verdicts = audit.phase_verdicts || {};
  if (verdicts[phase] === 'needs_revision' || verdicts[phase] === 'pass') return verdicts[phase];
  return audit.verdict === 'pass' ? 'pass' : '';
}

function newNovelPlotSkeletonPhaseLabel(phase) {
  const verdict = newNovelPlotSkeletonPhaseVerdict(phase);
  return verdict === 'pass' ? '已通过'
    : verdict === 'needs_revision' ? '需要返工'
    : newNovelPlotSkeletonAuditBusy ? '审查中…' : '待验证';
}

function newNovelPlotSkeletonPhaseFindings(phase) {
  return (newNovelPlotSkeletonAudit?.findings || []).filter(item => item.phase === phase);
}

async function refreshNewNovelPlotSkeleton() {
  if (newNovelLoading) return;
  if (!newNovelOutlineTemplatesReady()) {
    newNovelPlotSkeletonError = '请先在阶段顶部选择至少 1 个剧情模板。';
    render();
    return;
  }
  if (newNovelFlowVersion >= 5) resetNewNovelConstructionOutputs();
  const requestToken = ++newNovelPlotSkeletonToken;
  newNovelPlotSkeletonBusy = true;
  newNovelPlotSkeletonError = '';
  resetNewNovelPlotSkeletonProcess();
  newNovelPlotSkeletonAudit = null;
  newNovelPlotSkeletonAuditBusy = false;
  newNovelPlotSkeletonAuditError = '';
  newNovelPlotSkeletonAuditToken += 1;
  newNovelOutlineFlow = null;
  clearNewNovelOutlineAudit();
  delete newNovelStageSummaries.world;
  newNovelCompleted.delete(4);
  render();
  try {
    const messages = newNovelChat.world.length ? newNovelChat.world : [{
      role: 'user',
      content: '请根据已选世界观、作品基础和多个剧情模板（完整剧情/开头模板/过渡模板/副本探索模板），先融合拼装前期/中期/后期三阶段宏观剧情骨架；开头模板用于开局钩子，过渡模板用于阶段衔接，副本模板用于独立探索段；先不用填入具体角色/势力名称。',
    }];
    const data = await postGeneration(`${API_BASE_URL}/novel-assistant/plot-skeleton/stream`,
      newNovelStagePayload('world', messages), (event, chunk) => {
        if (requestToken !== newNovelPlotSkeletonToken) return;
        if (event === 'delta') {
          newNovelPlotSkeletonProcess.text += chunk.text || '';
          scheduleNewNovelPlotSkeletonRender();
        } else if (event === 'thinking') {
          newNovelPlotSkeletonProcess.thinking += chunk.text || '';
          scheduleNewNovelPlotSkeletonRender();
        }
      });
    if (requestToken !== newNovelPlotSkeletonToken) return;
    newNovelPlotSkeleton = data;
    if (!newNovelPlotSkeletonProcess.text) {
      newNovelPlotSkeletonProcess.text = JSON.stringify(data, null, 2);
    }
    newNovelStageSummaries.world = {
      summary: data.summary || '',
      key_points: Array.isArray(data.key_points) ? data.key_points : [],
    };
  } catch (error) {
    if (requestToken !== newNovelPlotSkeletonToken) return;
    newNovelPlotSkeletonError = error.message;
    notify(`剧情骨架生成失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelPlotSkeletonToken) {
      newNovelPlotSkeletonBusy = false;
      newNovelPlotSkeletonProcess.open = false;
      render();
      scheduleNewNovelAutoSave();
      if (newNovelPlotSkeleton) void refreshNewNovelPlotSkeletonAudit();
    }
  }
}

async function refreshNewNovelPlotSkeletonAudit() {
  if (newNovelLoading || !newNovelPlotSkeleton) return;
  const requestToken = ++newNovelPlotSkeletonAuditToken;
  newNovelPlotSkeletonAuditBusy = true;
  newNovelPlotSkeletonAuditError = '';
  newNovelPlotSkeletonAudit = null;
  newNovelCompleted.delete(4);
  render();
  try {
    const payload = {
      ...newNovelWorkPayload('world'),
      plot_skeleton: newNovelPlotSkeleton,
      reference_templates: newNovelOutlineReferenceTemplates(),
    };
    const data = await post('/novel-assistant/plot-skeleton/audit', payload);
    if (requestToken !== newNovelPlotSkeletonAuditToken) return;
    newNovelPlotSkeletonAudit = data;
  } catch (error) {
    if (requestToken !== newNovelPlotSkeletonAuditToken) return;
    newNovelPlotSkeletonAudit = null;
    newNovelPlotSkeletonAuditError = error.message;
    notify(`剧情骨架阶段审查失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelPlotSkeletonAuditToken) {
      newNovelPlotSkeletonAuditBusy = false;
      render();
      scheduleNewNovelAutoSave();
      if (newNovelPlotSkeletonPassed()) {
        queueMicrotask(() => { void prepareNewNovelConstructionRosters(); });
      }
    }
  }
}

function resetNewNovelConstructionOutputs(options = {}) {
  const keepSkeleton = Boolean(options.keepSkeleton);
  const keepFactions = Boolean(options.keepFactions);
  if (!keepSkeleton) newNovelPlotSkeletonToken += 1;
  if (!keepFactions) {
    newNovelFactionToken += 1;
    newNovelFactionAuditToken += 1;
    newNovelFactionRoster = null;
    newNovelFactionAudit = null;
    newNovelFactionBusy = false;
    newNovelFactionAuditBusy = false;
    newNovelFactionError = '';
    newNovelFactionAuditError = '';
  }
  newNovelRosterToken += 1;
  newNovelRoster = null;
  newNovelRosterBusy = false;
  newNovelRosterError = '';
  newNovelProtagonistName = '';
  newNovelLifecycleToken += 1;
  newNovelLifecyclePlan = null;
  newNovelLifecycleBusy = false;
  newNovelLifecycleError = '';
  newNovelCastPlanToken += 1;
  newNovelCastPlan = null;
  newNovelCastPlanBusy = false;
  newNovelCastPlanError = '';
  newNovelConstructionPreparedKey = '';
  newNovelAutoTemplateKey.faction = '';
  if (!keepFactions) newNovelAutoTemplateKey.character = '';
  newNovelOutlineFlow = null;
  clearNewNovelOutlineAudit();
  if (keepSkeleton) clearNewNovelPlotSkeletonAudit();
  else clearNewNovelPlotSkeleton();
  delete newNovelStageSummaries.faction;
  delete newNovelStageSummaries.character;
  delete newNovelStageSummaries.world;
  newNovelCompleted.delete(2);
  newNovelCompleted.delete(3);
  newNovelCompleted.delete(4);
  if (options.clearSelections) {
    newNovelSelected.faction.clear();
    newNovelSelected.character.clear();
  }
}

function newNovelConstructionReady() {
  return Boolean(
    newNovelPlotSkeletonPassed()
    && !newNovelPlotSkeletonBusy
    && !newNovelPlotSkeletonAuditBusy
    && newNovelFactionStageReady()
    && newNovelCharacterStageReady()
    && newNovelLifecyclePlan
    && !newNovelLifecycleBusy
  );
}

async function refreshNewNovelLifecyclePlan() {
  if (newNovelLoading) return;
  if (!newNovelPlotSkeletonPassed()) {
    newNovelLifecycleError = '请先生成并通过总体剧情骨架验证。';
    render();
    return;
  }
  if (!newNovelFactionStageReady() || !newNovelCharacterStageReady()) {
    newNovelLifecycleError = '请先完成势力与角色生成；系统会自动确定主角。';
    render();
    return;
  }
  const requestToken = ++newNovelLifecycleToken;
  newNovelLifecycleBusy = true;
  newNovelLifecycleError = '';
  newNovelLifecyclePlan = null;
  render();
  try {
    const payload = {
      ...newNovelWorkPayload('world'),
      plot_skeleton: newNovelPlotSkeleton,
      factions: newNovelFactions(),
      characters: newNovelRoster?.characters || [],
    };
    const data = await post('/novel-assistant/lifecycle-plan', payload);
    if (requestToken !== newNovelLifecycleToken) return;
    newNovelLifecyclePlan = data;
  } catch (error) {
    if (requestToken !== newNovelLifecycleToken) return;
    newNovelLifecyclePlan = null;
    newNovelLifecycleError = error.message;
    notify(`生命周期规划失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelLifecycleToken) {
      newNovelLifecycleBusy = false;
      render();
      scheduleNewNovelAutoSave();
    }
  }
}

function newNovelCastOption(kind, item) {
  return {
    name: item.name || '',
    source: item.source || '',
    genre: item.genre || '',
    summary: String(item.summary || '').slice(0, 260),
    faction_type: kind === 'faction' ? (item.faction_type || '') : '',
    alignment: kind === 'faction' ? (item.alignment || '') : '',
    role_position: kind === 'character' ? (item.role_position || '') : '',
    role_functions: kind === 'character' && Array.isArray(item.role_functions)
      ? item.role_functions : [],
    lead_candidate: kind === 'character' ? Boolean(item.lead_candidate) : false,
    factions: kind === 'character' && Array.isArray(item.factions) ? item.factions : [],
  };
}

function newNovelResolveCastChoice(kind, choice) {
  const items = newNovelTemplates[kind] || [];
  const name = String(choice?.name || '').trim();
  const source = String(choice?.source || '').trim();
  const matches = items.filter(item => String(item.name || '').trim() === name);
  if (!matches.length) return null;
  if (source) {
    const exact = matches.find(item => String(item.source || '').trim() === source);
    if (exact) return exact;
  }
  return matches[0];
}

function applyNewNovelCastPlanTemplates(plan) {
  if (!plan) return;
  const factions = (plan.faction_templates || [])
    .map(choice => newNovelResolveCastChoice('faction', choice)).filter(Boolean);
  const characters = (plan.character_templates || [])
    .map(choice => newNovelResolveCastChoice('character', choice)).filter(Boolean);
  newNovelSelected.faction = new Set(factions.map(item => String(item.id)));
  newNovelSelected.character = new Set(characters.map(item => String(item.id)));
  newNovelAutoTemplateKey.faction = newNovelAutoFactionKey();
  newNovelAutoTemplateKey.character = newNovelAutoCharacterKey();
}

async function refreshNewNovelCastPlan(options = {}) {
  if (newNovelLoading) return;
  if (!newNovelPlotSkeletonPassed()) {
    newNovelCastPlanError = '请先生成并通过总体剧情骨架验证。';
    render();
    return;
  }
  const factionOptions = (newNovelTemplates.faction || []).map(item => newNovelCastOption('faction', item));
  const characterOptions = (newNovelTemplates.character || []).map(item => newNovelCastOption('character', item));
  if (!factionOptions.length || !characterOptions.length) {
    newNovelCastPlanError = '势力或角色模板库为空，无法让 AI 选角。';
    render();
    return;
  }
  const requestToken = ++newNovelCastPlanToken;
  newNovelCastPlanBusy = true;
  newNovelCastPlanError = '';
  newNovelCastPlan = null;
  render();
  let succeeded = false;
  try {
    const payload = {
      ...newNovelWorkPayload('world'),
      plot_skeleton: newNovelPlotSkeleton,
      faction_options: factionOptions,
      character_options: characterOptions,
    };
    const data = await post('/novel-assistant/cast-plan', payload);
    if (requestToken !== newNovelCastPlanToken) return;
    newNovelCastPlan = data;
    applyNewNovelCastPlanTemplates(data);
    succeeded = true;
  } catch (error) {
    if (requestToken !== newNovelCastPlanToken) return;
    newNovelCastPlan = null;
    newNovelCastPlanError = error.message;
    notify(`AI 选角分析失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelCastPlanToken) {
      newNovelCastPlanBusy = false;
      render();
      scheduleNewNovelAutoSave();
      if (succeeded && options.thenPrepare) {
        void prepareNewNovelConstructionRosters({force: true});
      }
    }
  }
}

function newNovelCastPlanBlock() {
  if (!newNovelPlotSkeletonPassed()) return null;
  const ready = newNovelPlotSkeletonPassed() && !newNovelCastPlanBusy;
  const header = element('div', {class: 'new-novel-flow-head'},
    element('div', {class: 'new-novel-flow-heading'},
      element('strong', {}, 'AI 选角与势力分析'),
      muted(newNovelCastPlanBusy ? '正在根据融合骨架分析所需势力、角色与节点需求…'
        : newNovelCastPlan ? '已生成节点需求清单' : '等待 AI 分析')),
    actions(button(newNovelCastPlanBusy ? '分析中…' : '重新分析',
      () => void refreshNewNovelCastPlan({thenPrepare: true}), 'secondary',
      !ready)));
  if (newNovelCastPlanError) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, muted(`AI 选角分析失败：${newNovelCastPlanError}`));
  }
  if (newNovelCastPlanBusy) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, element('div', {class: 'new-novel-flow-empty'},
        muted('AI 正在读取全部骨架节点并从模板库挑选势力/角色模板…')));
  }
  if (!newNovelCastPlan) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, element('div', {class: 'new-novel-flow-empty'},
        muted('AI 会根据融合骨架分析需要的势力、相关角色、每个节点所需数量与预期模板。')));
  }
  const plan = newNovelCastPlan;
  const factionNames = (plan.faction_templates || []).map(item => item.name).filter(Boolean);
  const characterNames = (plan.character_templates || []).map(item => item.name).filter(Boolean);
  return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
    header,
    plan.summary ? prose(plan.summary) : null,
    factionNames.length ? muted(`AI 选定势力模板：${factionNames.join('、')}`) : null,
    characterNames.length ? muted(`AI 选定角色模板：${characterNames.join('、')}`) : null,
    (plan.nodes || []).length ? element('details', {class: 'new-novel-roster-collapse'},
      element('summary', {}, `各节点势力/角色需求（${(plan.nodes || []).length} 项）`),
      element('div', {class: 'plot-layout-list'},
        ...(plan.nodes || []).map(node => element('div', {class: 'plot-layout-item'},
          element('div', {class: 'plot-layout-head'},
            pill(node.phase),
            element('strong', {}, node.node_title || ''),
            pill(`势力 ${node.faction_count || 0}`),
            pill(`角色 ${node.character_count || 0}`)),
          muted(`势力模板：${(node.expected_faction_templates || []).join('、') || '无'}`),
          muted(`角色模板：${(node.expected_character_templates || []).join('、') || '无'}`),
          node.reason ? muted(node.reason) : null)))) : null);
}

async function prepareNewNovelConstructionRosters(options = {}) {
  if (newNovelLoading || !newNovelPlotSkeletonPassed()) return;
  const key = String(newNovelPlotSkeletonAudit?.skeleton_hash
    || newNovelPlotSkeleton?.summary || '');
  if (!key || (!options.force && newNovelConstructionPreparedKey === key)) return;
  newNovelConstructionPreparedKey = key;
  if (!newNovelCastPlan) {
    await refreshNewNovelCastPlan();
    if (!newNovelCastPlan) return;
  }
  applyNewNovelCastPlanTemplates(newNovelCastPlan);
  await refreshNewNovelFactions({preserveSkeleton: true, autoAudit: false});
  if (newNovelFactionRoster && !newNovelFactionAudit) {
    await refreshNewNovelFactionAudit();
  }
  if (!newNovelFactionStageReady()) return;
  await refreshNewNovelCharacters({preserveSkeleton: true});
  if (!(newNovelRoster?.characters || []).length) return;
  if (!newNovelProtagonistName) {
    const candidate = newNovelRoster.characters.find(item => newNovelCharacterCanBeProtagonist(item));
    if (candidate) {
      newNovelProtagonistName = candidate.name;
      render();
      scheduleNewNovelAutoSave();
    }
  }
  if (newNovelCharacterStageReady()) await refreshNewNovelLifecyclePlan();
}

function newNovelLifecycleList(items) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) return muted('暂无');
  return element('div', {class: 'plot-layout-list'},
    ...list.map(item => element('div', {class: 'plot-layout-item'},
      element('div', {class: 'plot-layout-head'},
        pill(item.lifecycle_stage || '未标注'),
        element('strong', {}, item.name || '')),
      item.function ? muted(`剧情作用：${item.function}`) : null,
      item.active_nodes?.length ? muted(`活跃节点：${item.active_nodes.join('、')}`) : null,
      item.note ? muted(item.note) : null)));
}

function newNovelLifecycleBlock() {
  const ready = newNovelPlotSkeletonPassed() && newNovelFactionStageReady() && newNovelCharacterStageReady();
  const header = element('div', {class: 'new-novel-flow-head'},
    element('div', {class: 'new-novel-flow-heading'},
      element('strong', {}, '势力与角色生命周期规划'),
      muted(newNovelLifecycleBusy ? '正在根据骨架节点规划…'
        : newNovelLifecyclePlan ? '已生成生命周期规划' : '等待势力与角色完成')),
    actions(button(newNovelLifecycleBusy ? '规划中…' : '重新规划',
      () => void refreshNewNovelLifecyclePlan(), 'secondary',
      !ready || newNovelLifecycleBusy)));
  if (newNovelLifecycleError) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, muted(`生命周期规划失败：${newNovelLifecycleError}`));
  }
  if (newNovelLifecycleBusy) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, element('div', {class: 'new-novel-flow-empty'}, muted('正在分析骨架节点并分配生命周期…')));
  }
  if (!newNovelLifecyclePlan) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      header, element('div', {class: 'new-novel-flow-empty'},
        muted(ready ? '点击「重新规划」生成势力与角色生命周期。'
          : '请先完成融合骨架验证、势力生成与角色生成。')));
  }
  const plan = newNovelLifecyclePlan;
  const stageOrder = ['前期', '前中期', '中后期', '贯穿全文'];
  const counts = list => stageOrder.map(stage => [stage, (list || []).filter(item => item.lifecycle_stage === stage).length]);
  return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
    header,
    plan.summary ? prose(plan.summary) : null,
    element('div', {class: 'hero-meta'},
      ...counts(plan.factions).map(([stage, count]) => pill(`${stage}势力 ${count}`)),
      ...counts(plan.characters).map(([stage, count]) => pill(`${stage}角色 ${count}`))),
    element('div', {class: 'new-novel-two'},
      element('div', {}, element('h4', {}, '势力生命周期'), newNovelLifecycleList(plan.factions)),
      element('div', {}, element('h4', {}, '角色生命周期'), newNovelLifecycleList(plan.characters))),
    ...(plan.key_points || []).map(item => muted(item)));
}

async function reworkNewNovelPlotSkeleton(phase, instruction = '') {
  if (!newNovelPlotSkeleton) throw new Error('请先生成剧情骨架。');
  const data = await post('/novel-assistant/plot-skeleton/rework', {
    ...newNovelWorkPayload('world'),
    plot_skeleton: newNovelPlotSkeleton,
    phase,
    instruction: String(instruction || '').trim(),
  });
  newNovelPlotSkeleton = data;
  resetNewNovelConstructionOutputs({keepSkeleton: true});
  clearNewNovelPlotSkeletonAudit();
  newNovelOutlineFlow = null;
  clearNewNovelOutlineAudit();
  delete newNovelStageSummaries.world;
  newNovelCompleted.delete(4);
  newNovelStage4Tab = 'skeleton';
  return data;
}

function openNewNovelPlotSkeletonRework(phase) {
  if (!newNovelPlotSkeleton || newNovelPlotSkeletonBusy) return;
  openAction({
    title: `返工${phase}剧情`,
    description: `只重写「${phase}」阶段，已通过的其他阶段保持不动；保存后会重新审查整份骨架。`,
    submit: '开始返工',
    fields: [{name: 'instruction', label: '返工要求（可留空）', type: 'textarea', rows: 4, maxlength: 2000,
      placeholder: '例如：把中期反转改为盟友背叛，但保留主角付出的代价和最终决战铺垫'}],
    send: async data => {
      await reworkNewNovelPlotSkeleton(phase, data.instruction);
      return {phase};
    },
    success: receipt => {
      render();
      scheduleNewNovelAutoSave();
      return `已重写${receipt?.phase || phase}阶段，正在重新审查剧情骨架。`;
    },
    after: () => { void refreshNewNovelPlotSkeletonAudit(); },
  });
}

function openNewNovelPlotSkeletonNodeEditor(phaseIndex, nodeIndex) {
  const phase = newNovelPlotSkeleton?.phases?.[phaseIndex];
  const node = phase?.nodes?.[nodeIndex];
  if (!node) return;
  openAction({
    title: `编辑${phase.phase}节点`,
    description: '修改后会清除阶段验证，保存后重新审查整份剧情骨架。',
    submit: '保存并重新验证',
    wide: true,
    fields: [
      {name: 'title', label: '节点标题', type: 'text', value: node.title || '', required: true, maxlength: 120},
      {name: 'summary', label: '剧情概要（80—220字）', type: 'textarea', value: node.summary || '', rows: 3, maxlength: 1200, required: true},
      {name: 'goal', label: '主角目标', type: 'textarea', value: node.goal || '', rows: 2, maxlength: 800, required: true},
      {name: 'obstacle', label: '阻力', type: 'textarea', value: node.obstacle || '', rows: 2, maxlength: 800, required: true},
      {name: 'cost', label: '代价', type: 'textarea', value: node.cost || '', rows: 2, maxlength: 800, required: true},
      {name: 'relationship_change', label: '关系变化', type: 'textarea', value: node.relationship_change || '', rows: 2, maxlength: 800, required: true},
      {name: 'foreshadowing', label: '伏笔/回收', type: 'textarea', value: node.foreshadowing || '', rows: 2, maxlength: 800, required: true},
    ],
    send: async data => {
      Object.assign(node, {
        title: String(data.title || '').trim(),
        summary: String(data.summary || '').trim(),
        goal: String(data.goal || '').trim(),
        obstacle: String(data.obstacle || '').trim(),
        cost: String(data.cost || '').trim(),
        relationship_change: String(data.relationship_change || '').trim(),
        foreshadowing: String(data.foreshadowing || '').trim(),
      });
      if (newNovelFlowVersion >= 5) {
        resetNewNovelConstructionOutputs({keepSkeleton: true});
      }
      clearNewNovelPlotSkeletonAudit();
      newNovelOutlineFlow = null;
      clearNewNovelOutlineAudit();
      newNovelCompleted.delete(4);
      return {phase: phase.phase};
    },
    success: receipt => {
      render();
      scheduleNewNovelAutoSave();
      return `${receipt?.phase || phase.phase}节点已保存，正在重新审查剧情骨架。`;
    },
    after: () => { void refreshNewNovelPlotSkeletonAudit(); },
  });
}

function newNovelPlotSkeletonFindingsCard(items) {
  if (!items?.length) return null;
  return element('div', {class: 'new-novel-skeleton-findings'},
    ...items.map(item => element('div', {class: `report-issue audit-${item.severity}`},
      element('div', {class: 'hero-meta'},
        pill(item.severity === 'fix' ? '必须返工' : '建议', item.severity === 'fix'),
        item.phase ? pill(item.phase) : null),
      element('strong', {}, item.title || ''),
      item.detail ? prose(item.detail) : null,
      item.suggestion ? muted(`建议：${item.suggestion}`) : null)));
}

function newNovelPlotSkeletonBlock() {
  if (newNovelLoading) return element('section', {class: 'new-novel-skeleton-panel'}, muted('正在读取模板…'));
  if (!newNovelOutlineTemplatesReady()) {
    return element('section', {class: 'new-novel-skeleton-panel'},
      element('div', {class: 'new-novel-flow-head'}, element('div', {class: 'new-novel-flow-heading'},
    element('strong', {}, '剧情骨架（宏观三阶段）'), muted('等待剧情模板'))),
      element('div', {class: 'new-novel-flow-empty'}, muted('请先在阶段顶部选择至少 1 个剧情模板。')));
  }
  if (!newNovelPlotSkeleton && !newNovelPlotSkeletonBusy && !newNovelPlotSkeletonError
      && !newNovelOutlineFlow && !newNovelLoading) {
    queueMicrotask(() => {
      if (!newNovelPlotSkeleton && !newNovelPlotSkeletonBusy && !newNovelPlotSkeletonError
          && !newNovelOutlineFlow && !newNovelLoading && newNovelStage === 2
          && newNovelConstructionTab === 'skeleton') {
        void refreshNewNovelPlotSkeleton();
      }
    });
  }
  if (newNovelPlotSkeletonBusy) {
    return element('section', {class: 'new-novel-skeleton-panel'},
      element('div', {class: 'new-novel-flow-head'}, element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, '剧情骨架（宏观三阶段）'), muted('正在根据模板、角色与对话生成…'))),
      element('div', {class: 'new-novel-skeleton-live'},
        element('div', {class: 'new-novel-flow-empty'},
          muted('正在生成前期/中期/后期三阶段剧情骨架；下面实时显示模型输出。')),
        newNovelPlotSkeletonStreamOutput('模型输出（实时）')));
  }
  const skeleton = newNovelPlotSkeleton;
  const audit = newNovelPlotSkeletonAudit;
  const phases = skeleton?.phases || [];
  const plotNames = newNovelSelectedTemplateSnapshots('plot').map(item => item.name).filter(Boolean);
  const globalFindings = (audit?.findings || []).filter(item => item.phase === '整体');
  const phaseSections = phases.map((phase, phaseIndex) => element('section', {
    class: `new-novel-skeleton-phase${newNovelPlotSkeletonPhaseVerdict(phase.phase) === 'needs_revision' ? ' needs-revision' : ''}`,
  },
    element('div', {class: 'new-novel-skeleton-phase-head'},
      element('span', {class: 'new-novel-skeleton-phase-name'}, phase.phase),
      element('span', {class: 'new-novel-skeleton-phase-goal'}, phase.goal || ''),
      element('span', {class: `pill${newNovelPlotSkeletonPhaseVerdict(phase.phase) === 'needs_revision' ? ' warm' : ''}`},
        newNovelPlotSkeletonPhaseLabel(phase.phase)),
      actions(button('返工本阶段', () => openNewNovelPlotSkeletonRework(phase.phase), 'secondary',
        newNovelPlotSkeletonBusy || newNovelPlotSkeletonAuditBusy))),
    (phase.arcs || []).length
      ? element('div', {class: 'new-novel-skeleton-template-note'},
        `篇章：${phase.arcs.map(arc => arc.title || arc.id || '未命名').join('、')}`)
      : null,
    element('div', {class: 'new-novel-skeleton-nodes'},
      ...(phase.nodes || []).map((node, nodeIndex) => element('button', {
        type: 'button',
        class: `new-novel-skeleton-node${node.size === '大' ? ' major' : ''}`,
        click: () => openNewNovelPlotSkeletonNodeEditor(phaseIndex, nodeIndex),
      },
        element('div', {class: 'new-novel-skeleton-node-head'},
          element('span', {class: `pill${node.size === '大' ? ' warm' : ''}`}, node.size === '大' ? '大篇幅' : '小篇幅'),
          element('strong', {}, node.title || '未命名节点'),
          node.node_function ? pill(node.node_function) : null),
        node.summary ? element('p', {class: 'new-novel-skeleton-node-summary'}, node.summary) : null,
        node.chapter_span ? element('p', {class: 'new-novel-skeleton-node-summary'}, `章节跨度：${node.chapter_span}`) : null))),
    newNovelPlotSkeletonFindingsCard(newNovelPlotSkeletonPhaseFindings(phase.phase))));
  const ending = skeleton?.ending;
  const hasProcess = Boolean(newNovelPlotSkeletonProcess.text || newNovelPlotSkeletonProcess.thinking);
  return element('section', {class: 'new-novel-skeleton-panel'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, skeleton ? '剧情骨架 · 前期 / 中期 / 后期' : '剧情骨架（宏观三阶段）'),
        muted(skeleton
          ? (audit ? (newNovelPlotSkeletonPassed() ? '三阶段验证通过，可进入分卷大纲' : '存在必须返工项，请按阶段处理')
            : newNovelPlotSkeletonAuditBusy ? '正在审查阶段结构…' : '等待阶段审查')
          : newNovelPlotSkeletonError ? `生成失败：${newNovelPlotSkeletonError}` : '等待生成')),
      actions(
        hasProcess ? button('骨架融合过程', () => {
          newNovelPlotSkeletonProcess.open = !newNovelPlotSkeletonProcess.open;
          render();
        }, 'secondary') : null,
        button(skeleton ? '重新生成' : '生成剧情骨架', () => void refreshNewNovelPlotSkeleton(),
          skeleton ? 'secondary' : 'primary', newNovelPlotSkeletonBusy || newNovelPlotSkeletonAuditBusy),
        skeleton ? button(newNovelPlotSkeletonAuditBusy ? '审查中…' : '重新验证',
          () => void refreshNewNovelPlotSkeletonAudit(), 'secondary',
          newNovelPlotSkeletonBusy || newNovelPlotSkeletonAuditBusy) : null)),
    newNovelPlotSkeletonProcessPanel(),
    newNovelPlotSkeletonError ? muted(`剧情骨架生成失败：${newNovelPlotSkeletonError}`) : null,
    newNovelPlotSkeletonAuditError ? muted(`阶段审查失败：${newNovelPlotSkeletonAuditError}`) : null,
    element('div', {class: 'new-novel-skeleton-template-note', title: plotNames.join('、')},
      plotNames.length > 1
        ? `已选 ${plotNames.length} 个剧情模板，骨架会综合全部模板`
        : `已选 ${plotNames.length} 个剧情模板`),
    (skeleton?.story_threads || []).length
      ? element('div', {class: 'new-novel-skeleton-template-note'},
        `剧情线程：${skeleton.story_threads.map(thread => thread.name || thread.id || '未命名').join('、')}`)
      : null,
    skeleton?.promise?.text || skeleton?.promise?.core_question
      ? element('div', {class: 'new-novel-skeleton-template-note'},
        `读者承诺：${skeleton.promise.type || '未标注'} · ${skeleton.promise.text || ''}${skeleton.promise.core_question ? `（核心疑问：${skeleton.promise.core_question}）` : ''}`)
      : null,
    !skeleton ? element('div', {class: 'new-novel-flow-empty'}, muted('等待生成宏观剧情骨架…')) : null,
    ...phaseSections,
    ending ? element('section', {class: 'new-novel-skeleton-ending'},
      element('div', {class: 'new-novel-skeleton-phase-name'}, '结局收束'),
      element('div', {class: 'new-novel-skeleton-ending-grid'},
        element('div', {}, element('b', {}, '最终决战'), prose(ending.final_battle || '')),
        element('div', {}, element('b', {}, '战果与代价'), prose(ending.result || '')),
        element('div', {}, element('b', {}, '伏笔回收'), prose(ending.foreshadowing_resolution || '')),
        element('div', {}, element('b', {}, '结局 / 新平衡'), prose(ending.new_balance || '')),
        ending.hook ? element('div', {}, element('b', {}, '续作钩子'), prose(ending.hook)) : null)) : null,
    audit ? element('div', {class: 'new-novel-skeleton-audit'},
      element('div', {class: 'hero-meta'},
        pill(audit.verdict === 'pass' ? '阶段审查通过' : '需要返工', audit.verdict !== 'pass'),
        pill(`必须修正 ${(audit.findings || []).filter(item => item.severity === 'fix').length}`),
        pill(`建议 ${(audit.findings || []).filter(item => item.severity === 'advise').length}`)),
      audit.summary ? prose(audit.summary) : null,
      ...(audit.limitations || []).map(text => muted(text))) : null,
    newNovelPlotSkeletonFindingsCard(globalFindings));
}

function newNovelChatStageKey() {
  return newNovelStage === 2 ? 'faction' : newNovelStage === 3 ? 'character' : newNovelStage === 4 ? 'world' : '';
}

async function startNewNovelStageChat(key) {
  if (!key || newNovelLoading || newNovelChat[key].length || newNovelChatBusy) return;
  const label = {world: '世界观与大纲构造', faction: '关键势力构造',
    character: '关键角色构造', plot: '剧情拆分'}[key] || key;
  newNovelChatBusy = true;
  const requestToken = ++newNovelChatToken;
  render();
  try {
    const data = await post('/novel-assistant/stage-chat', newNovelStagePayload(key, [{
      role: 'user',
      content: `请先根据第一轮填写的作品基础与已选参考模板，直接给出 3 个可用的${label}候选方案；`
        + '每个方案按“选项N：具体设定与代价/影响。依据：为什么适合这本书（引用作品基础至少两项）。'
        + '灵感来源：引用已选模板名及借用的规则或结构；没有选模板就写无参考模板、基于作品基础原创”书写，'
        + '不得虚构模板；最后问我选哪一个或怎么组合。',
    }]));
    if (requestToken !== newNovelChatToken) return;
    newNovelChat[key].push({role: 'assistant', content: data.reply || '我暂时没有生成候选方案，请直接说说你的想法。'});
    updateNewNovelFlowAfterChat(key);
  } catch (error) {
    if (requestToken !== newNovelChatToken) return;
    newNovelChat[key].push({role: 'assistant', content: `候选方案生成失败：${error.message}。可以直接在下方输入你的想法。`});
  } finally {
    if (requestToken === newNovelChatToken) {
      newNovelChatBusy = false;
      render();
      scrollNewNovelChatToBottom();
      scheduleNewNovelAutoSave();
    }
  }
}

function regenerateNewNovelStageChat(key) {
  if (!key || newNovelChatBusy || newNovelSummaryBusy) return;
  newNovelChat[key] = [];
  delete newNovelStageSummaries[key];
  newNovelCompleted.delete(newNovelStage);
  newNovelChatToken += 1;
  render();
  void startNewNovelStageChat(key);
}

function refreshNewNovelStageChatForTemplate(kind) {
  if (newNovelFlowVersion >= 5) {
    refreshNewNovelConstructionForTemplate(kind);
    return;
  }
  if (kind === 'world' || kind === 'faction') {
    if (newNovelStage !== 2) return;
    newNovelChatToken += 1;
    newNovelChatBusy = false;
    newNovelSummaryBusy = false;
    newNovelChat.faction = [];
    newNovelChat.character = [];
    newNovelChat.world = [];
    delete newNovelStageSummaries.faction;
    newNovelChatDraft = '';
    newNovelFactionToken += 1;
    newNovelFactionAuditToken += 1;
    newNovelFactionRoster = null;
    newNovelFactionAudit = null;
    newNovelFactionBusy = false;
    newNovelFactionAuditBusy = false;
    newNovelFactionError = '';
    newNovelFactionAuditError = '';
    newNovelCompleted.delete(2);
    clearNewNovelDependentStages();
    if (kind === 'world') ensureNewNovelWorldBorrowDefaults();
    let autoFactions = [];
    if (kind === 'world') {
      autoFactions = autoPickNewNovelFactionTemplates();
      if (autoFactions.length) {
        newNovelSelected.faction = new Set(autoFactions.map(item => String(item.id)));
        newNovelAutoTemplateKey.faction = newNovelAutoFactionKey();
      }
    }
    notify(kind === 'world'
      ? (autoFactions.length
        ? `世界观模板已更新，已自动选取 ${autoFactions.length} 个势力模板，正在重新生成关键势力…`
        : '世界观模板已更新，正在按新模板重新生成关键势力…')
      : '势力模板已更新，正在按新模板重新生成关键势力…', '', 3000);
    render();
    if (newNovelWorldTemplateReady()) void refreshNewNovelFactions();
    return;
  }
  if (kind === 'character') {
    if (newNovelStage !== 3) return;
    newNovelChatToken += 1;
    newNovelChatBusy = false;
    newNovelSummaryBusy = false;
    newNovelChat.character = [];
    newNovelChat.world = [];
    delete newNovelStageSummaries.character;
    newNovelChatDraft = '';
    newNovelRosterToken += 1;
    newNovelRoster = null;
    newNovelProtagonistName = '';
    newNovelRosterError = '';
    newNovelRosterBusy = false;
    newNovelOutlineFlow = null;
    clearNewNovelPlotSkeleton();
    clearNewNovelOutlineAudit();
    delete newNovelStageSummaries.world;
    newNovelCompleted.delete(3);
    newNovelCompleted.delete(4);
    notify('角色模板已更新，正在按新模板重新生成关键角色…', '', 3000);
    render();
    if (newNovelFactionStageReady()) void refreshNewNovelCharacters();
    return;
  }
  if (kind === 'plot') {
    if (newNovelStage !== 4) return;
    newNovelChatToken += 1;
    newNovelChatBusy = false;
    newNovelSummaryBusy = false;
    newNovelChat.world = [];
    delete newNovelStageSummaries.world;
    newNovelChatDraft = '';
    newNovelOutlineToken += 1;
    newNovelOutlineFlow = null;
    clearNewNovelPlotSkeleton();
    clearNewNovelOutlineAudit();
    newNovelOutlineError = '';
    newNovelOutlineBusy = false;
    newNovelCompleted.delete(4);
    notify('剧情模板已更新，正在按新模板重新生成剧情骨架…', '', 3000);
    render();
    if (newNovelOutlineTemplatesReady()) void refreshNewNovelPlotSkeleton();
  }
}

function refreshNewNovelConstructionForTemplate(kind) {
  if (kind === 'world' || kind === 'plot') {
    resetNewNovelConstructionOutputs({clearSelections: true});
    if (kind === 'world') ensureNewNovelWorldBorrowDefaults();
    newNovelConstructionTab = 'world';
    notify(kind === 'world'
      ? '世界观已更新，请重新生成融合骨架。'
      : '剧情模板已更新，请重新生成融合骨架。', '', 3000);
    render();
    return;
  }
  if (kind === 'faction') {
    resetNewNovelConstructionOutputs({keepSkeleton: true});
    notify('势力模板已更新，正在重新生成势力。', '', 3000);
    render();
    if (newNovelWorldTemplateReady()) void refreshNewNovelFactions({preserveSkeleton: true});
    return;
  }
  if (kind === 'character') {
    resetNewNovelConstructionOutputs({keepSkeleton: true, keepFactions: true});
    notify('角色模板已更新，正在重新生成角色。', '', 3000);
    render();
    if (newNovelFactionStageReady() && newNovelProtagonistTemplateSelected()) {
      void refreshNewNovelCharacters({preserveSkeleton: true});
    }
  }
}

function scrollNewNovelChatToBottom() {
  requestAnimationFrame(() => {
    const messages = document.querySelector('.new-novel-chat-messages');
    if (messages) messages.scrollTop = messages.scrollHeight;
  });
}

function updateNewNovelFlowAfterChat(key) {
  if (key === 'faction' && newNovelStage === 2) void refreshNewNovelFactions();
  else if (key === 'character' && newNovelStage === 3) void refreshNewNovelCharacters();
  else if (key === 'world' && newNovelStage === 4) void refreshNewNovelOutlineFlow();
}

async function sendNewNovelStageChat(preset = '') {
  const key = newNovelChatStageKey();
  const content = (typeof preset === 'string' ? preset : '').trim() || newNovelChatDraft.trim();
  if (!key || !content || newNovelChatBusy) return;
  const pageScroll = document.querySelector('.workspace')?.scrollTop || 0;
  newNovelChat[key].push({role: 'user', content});
  delete newNovelStageSummaries[key];
  newNovelCompleted.delete(newNovelStage);
  newNovelChatDraft = '';
  newNovelChatBusy = true;
  const requestToken = ++newNovelChatToken;
  render();
  scrollNewNovelChatToBottom(pageScroll);
  try {
    const data = await post('/novel-assistant/stage-chat', newNovelStagePayload(key, newNovelChat[key]));
    if (requestToken !== newNovelChatToken) return;
    newNovelChat[key].push({role: 'assistant', content: data.reply || '我记下了，继续说说你的想法。'});
    updateNewNovelFlowAfterChat(key);
  } catch (error) {
    if (requestToken !== newNovelChatToken) return;
    newNovelChat[key].push({role: 'assistant', content: `这一轮没有完成：${error.message}`});
  } finally {
    if (requestToken === newNovelChatToken) {
      newNovelChatBusy = false;
      render();
      scrollNewNovelChatToBottom(pageScroll);
      scheduleNewNovelAutoSave();
    }
  }
}

async function confirmNewNovelStage() {
  const key = newNovelChatStageKey();
  if (!key || newNovelSummaryBusy) return;
  const messages = newNovelChat[key];
  if (!messages.some(message => message.role === 'user')) {
    notify('先和助手确认一轮，再生成构造。', 'error');
    return;
  }
  newNovelSummaryBusy = true;
  const requestToken = ++newNovelChatToken;
  render();
  try {
    const data = await post('/novel-assistant/stage-summary', newNovelStagePayload(key, messages));
    if (requestToken !== newNovelChatToken) return;
    newNovelStageSummaries[key] = data;
    newNovelCompleted.add(newNovelStage);
    notify('本阶段构造已生成。', '', 3000);
  } catch (error) {
    if (requestToken !== newNovelChatToken) return;
    notify(`构造生成失败：${error.message}`, 'error');
  } finally {
    if (requestToken === newNovelChatToken) {
      newNovelSummaryBusy = false;
      render();
      scrollNewNovelChatToBottom(document.querySelector('.workspace')?.scrollTop || 0);
      scheduleNewNovelAutoSave();
    }
  }
}

function newNovelChatOptions(key) {
  const messages = newNovelChat[key] || [];
  const last = messages[messages.length - 1];
  if (!last || last.role !== 'assistant') return [];
  return last.content.split(/(?=选项\s*[1-9]\s*[：:])/).map(part => {
    const match = part.match(/^选项\s*([1-9])\s*[：:]\s*([\s\S]*)$/);
    return match ? {number: match[1], text: match[2].trim()} : null;
  }).filter(Boolean);
}

function newNovelChatBlock(key, label) {
  const messages = newNovelChat[key];
  const flowStage = key === 'faction' || key === 'character' || key === 'world';
  if (!messages.length && !flowStage) queueMicrotask(() => { void startNewNovelStageChat(key); });
  const hasUser = messages.some(message => message.role === 'user');
  const summary = newNovelStageSummaries[key];
  const placeholder = key === 'faction' ? '和助手讨论势力，势力与体系检查会随对话更新'
    : key === 'character' ? '和助手讨论角色，角色图鉴会随对话更新'
    : '和助手讨论大纲，流程图会随对话更新';
  const input = element('textarea', {rows: 1, maxlength: 2000, value: newNovelChatDraft,
    placeholder: flowStage ? placeholder : '继续补充或追问；确认一轮后生成构造'});
  input.addEventListener('input', () => { newNovelChatDraft = input.value; });
  const send = button(newNovelChatBusy ? '正在回复…' : '发送', sendNewNovelStageChat, 'primary', newNovelChatBusy);
  const options = newNovelChatBusy || summary ? [] : newNovelChatOptions(key);
  return element('div', {class: 'new-novel-chat'},
    element('div', {class: 'new-novel-chat-head'},
      element('div', {},
        element('div', {class: 'new-novel-chat-title'},
          element('strong', {}, `${label} · ${flowStage ? '对话' : '确认对话'}`),
          summary ? element('span', {class: 'pill'}, '已生成') : null),
        summary ? null : muted(flowStage ? '对话会实时更新右侧结果并重新检查。'
          : hasUser ? '可以继续追问，或确认生成构造。' : '先和助手确认一轮，再生成构造。')),
      actions(summary ? button('查看详情', () => openNewNovelStageDetail(newNovelStage), 'secondary') : null,
        !flowStage && !summary ? button('按作品基础重拟', () => {
          if (hasUser) {
            void sendNewNovelStageChat('请重新对照第一轮作品基础和已选参考模板，重写上一轮三个候选方案；'
              + '每个方案按“选项N：具体设定与代价。依据：为什么适合这本书。灵感来源：参考模板或原创依据”重写，'
              + '不要沿用通用模板答案。');
          } else {
            regenerateNewNovelStageChat(key);
          }
        }, 'secondary', newNovelChatBusy || newNovelSummaryBusy) : null,
        !flowStage ? button(summary ? '重新生成构造' : '确认并生成构造',
          () => void confirmNewNovelStage(), 'primary', !hasUser || newNovelChatBusy || newNovelSummaryBusy) : null)),
    element('div', {class: 'new-novel-chat-messages'},
      ...(messages.length ? messages.map(message => element('div', {class: `new-novel-chat-message ${message.role}`},
        element('span', {}, message.role === 'user' ? '你' : '创作助手'), prose(message.content)))
        : [element('div', {class: 'new-novel-chat-message assistant'},
          element('span', {}, '创作助手'),
          prose(flowStage
            ? (key === 'faction'
              ? '右侧关键势力会按世界观与势力模板生成并自动检查，名称与设定会改名改写、不照搬模板；可以在这里直接说想调整哪个势力。'
              : key === 'character'
                ? '右侧关键角色已基于已构造的关键势力准备，角色名称与设定会改写；系统会自动生成并确定 1 位主角，其余角色作为配角/对手。'
                : '右侧大纲流程图会随对话更新，世界观与剧情会改名改写、不照搬模板；可以修改开始/结束节点，或在这里补充你的想法。')
            : (newNovelChatBusy ? '正在结合作品基础与参考模板生成候选方案…' : '正在准备候选方案…')))])),
    options.length ? element('div', {class: 'new-novel-chat-options'},
      ...options.map(option => button(`选项 ${option.number}`,
        () => void sendNewNovelStageChat(`选项${option.number}`), 'secondary', newNovelChatBusy))) : null,
    element('div', {class: 'new-novel-chat-compose'}, input, send));
}

function newNovelFlowCharacters(names) {
  return (names || []).filter(Boolean).map(name =>
    element('span', {class: `new-novel-chip${name === newNovelProtagonistName ? ' protagonist' : ''}`}, name));
}

function newNovelFlowFactions(names) {
  return (names || []).filter(Boolean).map(name => element('span', {class: 'new-novel-chip faction'}, name));
}

function newNovelRosterCard(character, selected, interactive = true, collapsible = true) {
  const lines = [
    ['定位', character.role],
    ['身份', character.identity],
    ['动机', character.motivation],
    ['冲突', character.conflict],
    ['弧线', character.arc],
    ['势力', character.faction],
  ].filter(([, value]) => value);
  const detailLines = lines.map(([label, value]) => element('p', {class: 'new-novel-roster-line'},
    element('b', {}, `${label}：`), value));
  const traitRow = (character.traits || []).length
    ? element('div', {class: 'new-novel-roster-tags'},
      ...character.traits.slice(0, 6).map(trait => element('span', {class: 'new-novel-chip'}, trait)))
    : null;
  const topActions = [];
  if (collapsible) {
    topActions.push(button('详情', () => openNewNovelCharacterDetail(character), 'secondary'));
  }
  return element('article', {class: `new-novel-roster-card${selected ? ' selected' : ''}`},
    element('div', {class: 'new-novel-roster-top'},
      element('div', {class: 'new-novel-roster-name'},
        element('strong', {}, character.name || '未命名角色'),
        selected ? element('span', {class: 'pill'}, '主角')
          : (character.template_source
            ? element('span', {class: 'pill'}, `模板：${character.template_source}${newNovelCharacterTemplateRole(character) ? ` · ${newNovelCharacterTemplateRole(character)}` : ''}`)
            : null)),
      topActions.length ? actions(...topActions) : null),
    collapsible ? null : [traitRow, ...detailLines]);
}

function editNewNovelFaction(faction) {
  const index = newNovelFactions().findIndex(item => item === faction
    || (item.name === faction.name && item.template_source === faction.template_source));
  if (index < 0) return;
  openAction({
    title: `编辑势力 · ${faction.name}`,
    description: '保存后会重新检查势力体系，并清空已生成的角色与大纲以便重新构造。',
    submit: '保存并重新检查',
    fields: [
      {name: 'name', label: '势力名称', type: 'text', required: true, maxlength: 80, value: faction.name || ''},
      {name: 'alignment', label: '势力立场', type: 'select', value: faction.alignment || '',
        choices: factionChoiceOptions(factionAlignments)},
      {name: 'behavior', label: '行事方式（可选）', type: 'select', value: faction.behavior || '',
        choices: factionChoiceOptions(factionBehaviors)},
      {name: 'power_rank', label: '力量梯队（全势力使用同一尺度）', type: 'text', maxlength: 80,
        value: faction.power_rank || '', placeholder: '例如：顶级、一流、二流、三流'},
      {name: 'base_power', label: '基础力量（来源与规模）', type: 'textarea', rows: 2, maxlength: 800,
        value: faction.base_power || ''},
      {name: 'special_power', label: '特殊力量 / 底牌（没有填“无”）', type: 'textarea', rows: 2, maxlength: 800,
        value: faction.special_power || ''},
      {name: 'special_limit', label: '特殊力量的代价 / 限制（没有填“无”）', type: 'textarea', rows: 2, maxlength: 800,
        value: faction.special_limit || ''},
      {name: 'structure', label: '组织架构（树形文本，├─/└─ 缩进）', type: 'textarea', rows: 8,
        maxlength: 3000, value: faction.structure || ''},
      {name: 'goal', label: '当前目标', type: 'textarea', rows: 2, maxlength: 500, value: faction.goal || ''},
      {name: 'resources', label: '资源', type: 'textarea', rows: 2, maxlength: 500, value: faction.resources || ''},
      {name: 'conflict', label: '核心冲突', type: 'textarea', rows: 2, maxlength: 500, value: faction.conflict || ''},
      {name: 'relation', label: '与其他势力的关系', type: 'textarea', rows: 2, maxlength: 500, value: faction.relation || ''},
    ],
    send: async data => {
      const next = newNovelFactions().slice();
      next[index] = {...next[index], ...data};
      newNovelFactionRoster = {...(newNovelFactionRoster || {}), factions: next};
      newNovelFactionAudit = null;
      newNovelFactionAuditError = '';
      newNovelCompleted.delete(2);
      clearNewNovelDependentStages();
      return {};
    },
    success: () => {
      render();
      scheduleNewNovelAutoSave();
      return '势力已更新，正在重新检查。';
    },
    after: () => {
      render();
      scheduleNewNovelAutoSave();
      void refreshNewNovelFactionAudit();
    },
  });
}

function newNovelRosterFactionCard(faction, interactive = true, collapsible = true) {
  const lines = [
    ['立场', faction.alignment],
    ['行事方式', faction.behavior],
    ['力量梯队', faction.power_rank],
    ['基础力量', faction.base_power],
    ['特殊力量', faction.special_power],
    ['特殊力量限制', faction.special_limit],
    ['目标', faction.goal],
    ['资源', faction.resources],
    ['冲突', faction.conflict],
    ['关系', faction.relation],
  ].filter(([, value]) => value);
  const detailLines = lines.map(([label, value]) => element('p', {class: 'new-novel-roster-line'},
    element('b', {}, `${label}：`), value));
  const topActions = [];
  if (collapsible) {
    topActions.push(button('详情', () => openNewNovelFactionDetail(faction), 'secondary'));
  }
  if (interactive) topActions.push(button('编辑', () => editNewNovelFaction(faction), 'secondary'));
  return element('article', {class: 'new-novel-roster-card new-novel-faction-card'},
    element('div', {class: 'new-novel-roster-top'},
      element('div', {class: 'new-novel-roster-name'},
        element('strong', {}, faction.name || '未命名势力'),
        faction.template_source ? element('span', {class: 'pill'}, `模板：${faction.template_source}`) : null),
      topActions.length ? actions(...topActions) : null),
    collapsible ? null : [ ...detailLines, factionStructureTree(faction.structure) ]);
}

const NEW_NOVEL_AUDIT_LABELS = {basic_power: '基础力量', special_power: '特殊力量',
  alignment_behavior: '阵营行为'};

function newNovelFactionAuditContent(factions, allowEdit = true) {
  const nodes = [];
  const audit = newNovelFactionAudit;
  if (newNovelFactionAuditBusy) {
    nodes.push(muted('正在检查势力基础力量、特殊力量与阵营行为…'));
    return nodes;
  }
  if (newNovelFactionAuditError) {
    nodes.push(muted(`势力体系检查失败：${newNovelFactionAuditError}`));
    return nodes;
  }
  if (!audit) {
    nodes.push(muted('势力生成后会自动检查；修改势力后也需要重新检查。'));
    return nodes;
  }
  const findings = audit.findings || [];
  const fixes = findings.filter(item => item.severity === 'fix').length;
  const advises = findings.length - fixes;
  nodes.push(element('div', {class: 'hero-meta'},
    pill(audit.verdict === 'pass' ? '检查通过' : '需要修订', audit.verdict !== 'pass'),
    pill(`必须修正 ${fixes}`), pill(`建议 ${advises}`)));
  if (audit.summary) nodes.push(prose(audit.summary));
  for (const text of audit.limitations || []) nodes.push(muted(text));
  if (!findings.length) nodes.push(muted('未发现必须修正或建议关注的问题。'));
  for (const item of findings) {
    const target = (item.factions || []).map(name => factions.find(faction => faction.name === name))
      .find(Boolean);
    nodes.push(element('article', {class: `report-issue audit-${item.severity}`},
      element('div', {class: 'hero-meta'},
        pill(item.severity === 'fix' ? '必须修正' : '建议', item.severity === 'fix'),
        pill(NEW_NOVEL_AUDIT_LABELS[item.category] || item.category),
        ...(item.factions || []).map(name => pill(name))),
      element('strong', {}, item.title || ''),
      item.detail ? prose(item.detail) : null,
      ...(item.evidence || []).map(ev => element('blockquote', {class: 'prose consistency-quote'},
        `${ev.source}${ev.field ? ` · ${ev.field}` : ''}：${ev.quote}`)),
      item.suggestion ? muted(`建议：${item.suggestion}`) : null,
      target && allowEdit ? actions(button('编辑相关势力', () => editNewNovelFaction(target), 'secondary')) : null));
  }
  return nodes;
}

const NEW_NOVEL_CAST_PAGE_SIZE = 2;

function newNovelCastPager(label, page, pageCount, onChange) {
  if (pageCount <= 1) return null;
  return element('div', {class: 'new-novel-cast-pager'},
    muted(`${label} · 第 ${page} / ${pageCount} 页`),
    actions(
      button('上一页', () => onChange(Math.max(1, page - 1)), 'secondary', page <= 1),
      button('下一页', () => onChange(Math.min(pageCount, page + 1)), 'secondary', page >= pageCount)));
}

function newNovelFactionBlock() {
  const selectedTemplates = newNovelSelected.faction.size;
  const expected = selectedTemplates ? Math.min(selectedTemplates, 12) : 4;
  const worldReady = newNovelWorldTemplateReady();
  const autoKey = newNovelAutoFactionKey();
  if (worldReady && !newNovelFactionRoster && !newNovelFactionBusy && !newNovelFactionError
      && !newNovelLoading && !selectedTemplates && newNovelAutoTemplateKey.faction !== autoKey) {
    const picked = autoPickNewNovelFactionTemplates();
    if (picked.length) {
      newNovelSelected.faction = new Set(picked.map(item => String(item.id)));
      scheduleNewNovelAutoSave();
    }
    newNovelAutoTemplateKey.faction = autoKey;
  }
  if (worldReady && !newNovelFactionRoster && !newNovelFactionBusy && !newNovelFactionError && !newNovelLoading) {
    queueMicrotask(() => {
      if (worldReady && !newNovelFactionRoster && !newNovelFactionBusy && !newNovelFactionError && !newNovelLoading) {
        void refreshNewNovelFactions({preserveSkeleton: newNovelFlowVersion >= 5});
      }
    });
  }
  const factions = newNovelFactions();
  const pageCount = Math.max(1, Math.ceil(factions.length / NEW_NOVEL_CAST_PAGE_SIZE));
  const page = Math.min(Math.max(1, newNovelFactionPage || 1), pageCount);
  newNovelFactionPage = page;
  const visibleFactions = factions.slice((page - 1) * NEW_NOVEL_CAST_PAGE_SIZE, page * NEW_NOVEL_CAST_PAGE_SIZE);
  const busy = newNovelFactionBusy;
  const audit = newNovelFactionAudit;
  const auditBusy = newNovelFactionAuditBusy;
  const status = busy ? '正在根据世界观、势力模板与对话生成…'
    : !worldReady ? '请先在阶段顶部选择 1 个世界观模板。'
    : !factions.length ? '等待关键势力生成。'
    : auditBusy ? '正在检查势力体系…'
    : newNovelFactionAuditError ? `势力体系检查失败：${newNovelFactionAuditError}`
    : audit ? (audit.verdict === 'pass'
      ? `势力体系检查已通过${(audit.findings || []).length ? `（${(audit.findings || []).length} 条建议可查看）` : ''}。`
      : `需要修订：必须修正 ${(audit.findings || []).filter(item => item.severity === 'fix').length} 项`
        + `${(audit.findings || []).some(item => item.severity === 'advise') ? `，建议 ${(audit.findings || []).filter(item => item.severity === 'advise').length} 项` : ''}。`)
    : '等待势力体系检查。';
  return element('section', {class: 'new-novel-flow-panel new-novel-roster-panel'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, `关键势力 · ${factions.length || expected}`),
        muted(status)),
      actions(
        button('查看', () => openNewNovelStageDetail(2), 'secondary', !factions.length),
    button('重新生成', () => void refreshNewNovelFactions({preserveSkeleton: newNovelFlowVersion >= 5}), 'secondary', busy || !worldReady || newNovelLoading),
        button(auditBusy ? '检查中…' : '重新检查', () => void refreshNewNovelFactionAudit(), 'secondary',
          busy || auditBusy || !worldReady || !factions.length || newNovelLoading))),
    newNovelFactionError ? muted(`关键势力生成失败：${newNovelFactionError}`) : null,
    element('div', {class: 'new-novel-flow-scroll new-novel-roster-scroll'},
      ...(factions.length
        ? [element('details', {class: 'new-novel-roster-collapse'},
            element('summary', {}, `势力体系检查 · ${auditBusy ? '检查中…' : newNovelFactionAuditError ? '检查失败'
              : audit?.verdict === 'pass' ? '已通过' : audit ? '需要修订' : '等待检查'}`),
            ...newNovelFactionAuditContent(factions)),
          element('div', {class: 'new-novel-roster-grid'},
            ...visibleFactions.map(faction => newNovelRosterFactionCard(faction))),
          newNovelCastPager('势力', page, pageCount, next => {
            newNovelFactionPage = next;
            render();
          })]
        : [muted(busy ? '正在根据世界观、势力模板与对话生成关键势力…'
          : (newNovelLoading ? '正在加载模板…'
            : (worldReady ? '等待关键势力。' : '请先在阶段顶部选择 1 个世界观模板。')))])));
}

function newNovelRosterBlock() {
  const selectedTemplates = newNovelSelected.character.size;
  const expected = Math.min(selectedTemplates, 30);
  const factionsReady = newNovelFactionStageReady();
  let protagonistTemplateReady = newNovelProtagonistTemplateSelected();
  const autoKey = newNovelAutoCharacterKey();
  if (factionsReady && !selectedTemplates && !newNovelRoster && !newNovelRosterBusy
      && !newNovelLoading && !newNovelRosterError && newNovelAutoTemplateKey.character !== autoKey) {
    const picked = autoPickNewNovelCharacterTemplates();
    if (picked.length) {
      newNovelSelected.character = new Set(picked.map(item => String(item.id)));
      scheduleNewNovelAutoSave();
    }
    newNovelAutoTemplateKey.character = autoKey;
    protagonistTemplateReady = newNovelProtagonistTemplateSelected();
  }
  if (factionsReady && protagonistTemplateReady && !newNovelRoster && !newNovelRosterBusy
      && !newNovelLoading && !newNovelRosterError) {
    queueMicrotask(() => {
      if (factionsReady && protagonistTemplateReady && !newNovelRoster && !newNovelRosterBusy
          && !newNovelRosterError) void refreshNewNovelCharacters({preserveSkeleton: newNovelFlowVersion >= 5});
    });
  }
  const characters = newNovelRoster?.characters || [];
  const pageCount = Math.max(1, Math.ceil(characters.length / NEW_NOVEL_CAST_PAGE_SIZE));
  const page = Math.min(Math.max(1, newNovelCharacterPage || 1), pageCount);
  newNovelCharacterPage = page;
  const visibleCharacters = characters.slice((page - 1) * NEW_NOVEL_CAST_PAGE_SIZE, page * NEW_NOVEL_CAST_PAGE_SIZE);
  const protagonist = newNovelProtagonist();
  const busy = newNovelRosterBusy;
  const emptyText = busy ? '正在根据角色模板与已构造势力生成关键角色…'
    : newNovelLoading ? '正在加载模板…'
    : !factionsReady ? '请先完成关键势力构造并通过势力体系检查。'
    : !protagonistTemplateReady
      ? '请先在阶段顶部选择至少 1 个角色模板；系统会自动确定 1 位主角。'
    : '等待关键角色。';
  return element('section', {class: 'new-novel-flow-panel new-novel-roster-panel'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, `关键角色 · ${characters.length || expected}`),
        muted(busy ? '正在根据模板与对话更新…'
          : !factionsReady ? '请先完成关键势力构造并通过势力体系检查。'
        : !protagonistTemplateReady ? '请先在阶段顶部选择至少 1 个角色模板；系统会自动确定 1 位主角。'
        : `${protagonist ? `主角：${protagonist.name}` : '系统会自动确定 1 位主角'}`)),
      actions(
        button('查看', () => openNewNovelStageDetail(3), 'secondary', !characters.length),
    button('重新生成', () => void refreshNewNovelCharacters({preserveSkeleton: newNovelFlowVersion >= 5}), 'secondary',
          busy || !factionsReady || !protagonistTemplateReady || newNovelLoading))),
    newNovelRosterError ? muted(`关键角色生成失败：${newNovelRosterError}`) : null,
    element('div', {class: 'new-novel-flow-scroll new-novel-roster-scroll'},
      ...(characters.length
        ? [element('div', {class: 'new-novel-roster-grid'},
            ...visibleCharacters.map(character => newNovelRosterCard(character,
              character.name === newNovelProtagonistName && newNovelCharacterCanBeProtagonist(character)))),
          newNovelCastPager('角色', page, pageCount, next => {
            newNovelCharacterPage = next;
            render();
          })]
        : [muted(emptyText)])));
}

function newNovelFlowNodeCard(node, kind = 'beat', collapsible = false) {
  if (!node) return null;
  const label = {start: '开始', end: '结束', beat: '节点'}[kind] || '节点';
  return element(collapsible ? 'details' : 'article',
    {class: `new-novel-flow-node new-novel-flow-node-${kind}`},
    element(collapsible ? 'summary' : 'div', {class: 'new-novel-flow-node-head'},
      element('span', {class: 'new-novel-flow-node-label'}, label),
      element('strong', {}, node.title || label),
      kind === 'beat' && node.node_type
        ? element('span', {class: `pill new-novel-node-type type-${node.node_type === '转折切换' ? 'switch'
          : node.node_type === '大剧情' ? 'major' : 'small'}`}, node.node_type) : null,
      node.phase ? element('span', {class: 'pill'}, node.phase) : null),
    node.summary ? element('p', {class: 'new-novel-flow-summary'}, node.summary) : null,
    node.characters?.length ? element('div', {class: 'new-novel-flow-chars'},
      ...newNovelFlowCharacters(node.characters)) : null,
    node.factions?.length ? element('div', {class: 'new-novel-flow-chars'},
      ...newNovelFlowFactions(node.factions)) : null,
    ...(node.cause ? [element('p', {class: 'new-novel-flow-line'}, element('b', {}, '起因：'), node.cause)] : []),
    ...(node.effect ? [element('p', {class: 'new-novel-flow-line'}, element('b', {}, '结果：'), node.effect)] : []),
    ...(node.foreshadowing ? [element('p', {class: 'new-novel-flow-line'},
      element('b', {}, '伏笔：'), node.foreshadowing)] : []));
}

const NEW_NOVEL_OUTLINE_AUDIT_LABELS = {
  opening_hook: '开局事件', golden_finger: '金手指', character_function: '角色功能',
  faction_antagonist: '势力与反派', escalation_route: '升级路线', ending: '结局',
  name_swap: '换名不改结构', world_fusion: '世界观融合',
};

function newNovelOutlineAuditContent() {
  const nodes = [];
  const audit = newNovelOutlineAudit;
  if (newNovelOutlineAuditBusy) {
    nodes.push(muted('正在对照所选模板审查大纲的结构原创性…'));
    return nodes;
  }
  if (newNovelOutlineAuditError) {
    nodes.push(muted(`大纲结构审查失败：${newNovelOutlineAuditError}`));
    return nodes;
  }
  if (!audit) {
    nodes.push(muted('大纲生成后会自动检查是否只复刻了模板的剧情骨架。'));
    return nodes;
  }
  const findings = audit.findings || [];
  const fixes = findings.filter(item => item.severity === 'fix').length;
  const advises = findings.length - fixes;
  nodes.push(element('div', {class: 'hero-meta'},
    pill(audit.verdict === 'pass' ? '结构审查通过' : '需要重构', audit.verdict !== 'pass'),
    pill(`必须修正 ${fixes}`), pill(`建议 ${advises}`)));
  if (audit.summary) nodes.push(prose(audit.summary));
  for (const text of audit.limitations || []) nodes.push(muted(text));
  if (!findings.length) nodes.push(muted('未发现明确的结构复刻问题。'));
  for (const item of findings) {
    nodes.push(element('article', {class: `report-issue audit-${item.severity}`},
      element('div', {class: 'hero-meta'},
        pill(item.severity === 'fix' ? '必须修正' : '建议', item.severity === 'fix'),
        pill(NEW_NOVEL_OUTLINE_AUDIT_LABELS[item.category] || item.category),
        ...(item.template_refs || []).map(name => pill(`模板：${name}`)),
        ...(item.node_titles || []).map(name => pill(`节点：${name}`))),
      element('strong', {}, item.title || ''),
      item.detail ? prose(item.detail) : null,
      ...(item.evidence || []).map(ev => element('blockquote', {class: 'prose consistency-quote'},
        `${ev.source}${ev.field ? ` · ${ev.field}` : ''}：${ev.quote}`)),
      item.suggestion ? muted(`建议：${item.suggestion}`) : null));
  }
  return nodes;
}

function newNovelOutlineAuditSection() {
  if (!newNovelOutlineFlow) return null;
  return element('div', {class: 'new-novel-outline-audit'},
    element('div', {class: 'new-novel-roster-section new-novel-outline-audit-head'},
      element('span', {}, '大纲结构原创性审查'),
      button(newNovelOutlineAuditBusy ? '审查中…' : '重新审查',
        () => void refreshNewNovelOutlineAudit(), 'secondary',
        newNovelOutlineAuditBusy || newNovelOutlineBusy || newNovelLoading)),
    ...newNovelOutlineAuditContent());
}

function newNovelOutlineReferenceTemplates() {
  const worlds = newNovelSelectedWorldEntries().map((entry, index) => ({
    ...entry.snapshot,
    template_kind: index === 0 ? 'world' : 'world_aux',
    ...(index === 0 ? {} : {
      borrow_dimensions: [...(newNovelWorldBorrow[entry.id] || ['faction_ecology'])],
    }),
  }));
  return [...worlds, ...['faction', 'character', 'plot'].flatMap(kind =>
    newNovelSelectedTemplateSnapshots(kind).map(item => ({...item, template_kind: kind})))];
}

function openNewNovelFlowEndsEditor() {
  const flow = newNovelOutlineFlow;
  if (!flow) return;
  openAction({
    title: '编辑开始 / 结束节点',
    description: '开始和结束由助手自动生成；这里可以改成你指定的开篇处境与最终结局，保存后会重新展开中间树。留空则恢复自动生成。',
    submit: '保存并更新流程图',
    fields: [
      {name: 'start', label: '开始节点', type: 'textarea', value: newNovelFlowStart || flow.start?.summary || '', rows: 3, maxlength: 2000},
      {name: 'end', label: '结束节点', type: 'textarea', value: newNovelFlowEnd || flow.end?.summary || '', rows: 3, maxlength: 2000},
    ],
    send: async data => {
      newNovelFlowStart = String(data.start || '').trim();
      newNovelFlowEnd = String(data.end || '').trim();
      return {};
    },
    success: () => {
      render();
      scheduleNewNovelAutoSave();
      return '开始/结束节点已保存，正在更新大纲流程图。';
    },
    after: () => { void refreshNewNovelOutlineFlow(); },
  });
  $('action-dialog').classList.add('new-novel-flow-ends-dialog');
}

function newNovelOutlineFlowBlock() {
  const protagonist = newNovelProtagonist();
  const hasRoster = Boolean(protagonist && (newNovelRoster?.characters || []).length);
  if (newNovelPlotSkeleton && !newNovelPlotSkeletonPassed()) {
    return element('section', {class: 'new-novel-flow-panel new-novel-outline-panel'},
      element('div', {class: 'new-novel-flow-head'},
        element('div', {class: 'new-novel-flow-heading'}, element('strong', {}, '完整大纲流程图'),
          muted('等待剧情骨架三阶段验证通过'))),
      element('div', {class: 'new-novel-flow-scroll new-novel-flow-empty'},
        muted('请先在「剧情骨架」页签处理必须返工项，三阶段全部通过后再生成分卷大纲。')));
  }
  if (!hasRoster) {
    return element('section', {class: 'new-novel-flow-panel new-novel-outline-panel'},
      element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'}, element('strong', {}, '完整大纲流程图'),
          muted('主角确定后自动展开'))),
      element('div', {class: 'new-novel-flow-scroll new-novel-flow-empty'},
        muted('先在关键角色构造阶段选择一个主角，再回来生成从开始到结束的树形大纲。')));
  }
  if (!newNovelOutlineTemplatesReady()) {
    return element('section', {class: 'new-novel-flow-panel new-novel-outline-panel'},
      element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'}, element('strong', {}, '完整大纲流程图'),
          muted(`主角：${protagonist.name} · 等待模板`))),
      element('div', {class: 'new-novel-flow-scroll new-novel-flow-empty'},
      muted(`${newNovelWorldTemplateReady() ? '' : '请先在关键势力构造阶段选择主世界观并设置辅助借鉴维度；'}`
    + '请在阶段顶部选择至少 1 个剧情模板（可多选，最多 12 个）。')));
  }
  if (!newNovelOutlineFlow && !newNovelOutlineBusy && !newNovelLoading && !newNovelOutlineError
      && newNovelSkeletonGateSatisfied()) {
    queueMicrotask(() => {
      if (!newNovelOutlineFlow && !newNovelOutlineBusy && !newNovelOutlineError
          && newNovelSkeletonGateSatisfied()) {
        void refreshNewNovelOutlineFlow();
      }
    });
  }
  const flow = newNovelOutlineFlow;
  const volumes = flow?.volumes || [];
  const paths = flow?.paths || [];
  if (flow && !newNovelOutlineAudit && !newNovelOutlineAuditBusy && !newNovelOutlineAuditError
      && !newNovelOutlineBusy && !newNovelLoading) {
    queueMicrotask(() => {
      if (newNovelOutlineFlow && !newNovelOutlineAudit && !newNovelOutlineAuditBusy
          && !newNovelOutlineAuditError && !newNovelOutlineBusy && !newNovelLoading) {
        void refreshNewNovelOutlineAudit();
      }
    });
  }
  const outlineStatus = newNovelOutlineBusy ? '正在根据对话与角色更新…'
    : newNovelOutlineAuditBusy ? '正在审查结构原创性…'
    : newNovelOutlineAuditError ? `结构审查失败：${newNovelOutlineAuditError}`
    : !newNovelOutlineAudit ? `主角：${protagonist.name} · 等待结构审查`
    : newNovelOutlineAudit.verdict === 'pass'
      ? `主角：${protagonist.name} · 结构审查通过`
      : `主角：${protagonist.name} · 需要重构：必须修正 `
        + `${(newNovelOutlineAudit.findings || []).filter(item => item.severity === 'fix').length} 项`;
  return element('section', {class: 'new-novel-flow-panel new-novel-outline-panel'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, flow ? `完整大纲流程图 · ${volumes.length} 卷` : '完整大纲流程图'),
        muted(outlineStatus)),
      actions(
        button('查看', () => openNewNovelStageDetail(4), 'secondary', !flow),
        button('编辑开始/结束', openNewNovelFlowEndsEditor, 'secondary', !flow || newNovelOutlineBusy),
        button('重新生成', () => void refreshNewNovelOutlineFlow(), 'secondary', newNovelOutlineBusy))),
    newNovelOutlineError ? muted(`完整大纲流程图生成失败：${newNovelOutlineError}`) : null,
    element('div', {class: 'new-novel-flow-scroll'},
      ...(flow ? [
        newNovelOutlineAuditSection(),
        (flow.story_threads || []).length ? element('p', {class: 'new-novel-flow-summary'},
          `剧情线程：${flow.story_threads.map(thread => thread.name || thread.id || '未命名').join('、')}`) : null,
        newNovelFlowNodeCard(flow.start, 'start', true),
        element('div', {class: 'new-novel-flow-arrow'}, '↓'),
        ...volumes.map((volume, index) => element('details', {class: 'new-novel-flow-volume', open: index === 0},
          element('summary', {class: 'new-novel-flow-volume-head'},
            element('span', {class: 'new-novel-flow-node-label'}, `第 ${index + 1} 卷`),
            element('strong', {}, volume.title || `第 ${index + 1} 卷`),
            volume.phase ? element('span', {class: 'pill'}, volume.phase) : null),
          element('div', {class: 'new-novel-flow-volume-body'},
            volume.summary ? element('p', {class: 'new-novel-flow-summary'}, volume.summary) : null,
            (volume.arcs || []).length ? element('p', {class: 'new-novel-flow-summary'},
              `篇章：${volume.arcs.map(arc => arc.title || arc.id || '未命名').join('、')}`) : null,
            volume.characters?.length ? element('div', {class: 'new-novel-flow-chars'},
              ...newNovelFlowCharacters(volume.characters)) : null,
            volume.factions?.length ? element('div', {class: 'new-novel-flow-chars'},
              ...newNovelFlowFactions(volume.factions)) : null,
            ...(volume.children || []).map(child => newNovelFlowNodeCard(child, 'beat'))))),
        element('div', {class: 'new-novel-flow-arrow'}, '↓'),
        newNovelFlowNodeCard(flow.end, 'end', true),
        paths.length ? element('details', {class: 'new-novel-flow-paths'},
          element('summary', {}, `角色走向 · ${paths.length} 人`),
          ...paths.map(path => element('div', {class: 'new-novel-flow-path'},
            element('strong', {}, path.name || '未命名角色'),
            element('span', {class: `pill${path.presence === '全程' ? ' protagonist' : ''}`}, path.presence || '阶段'),
            muted(`${(path.volumes || []).join('、') || '出场阶段未注明'}${path.note ? ` · ${path.note}` : ''}`)))) : null,
      ] : [muted(newNovelOutlineBusy ? '正在根据比例、模板、关键势力与角色生成完整大纲…' : '等待完整大纲。')])));
}

function openNewNovelStageDetail(id) {
  const stage = NEW_NOVEL_STAGES.find(([value]) => value === id);
  if (!stage) return;
  const selectedNames = kind => [...newNovelSelected[kind]]
    .map(value => newNovelTemplates[kind].find(item => String(item.id) === value))
    .filter(Boolean).map(item => item.name);
  const weights = [...newNovelDraft.ratio].map(Number);
  const totalWords = Number(newNovelDraft.words) || 0;
  const weightSum = weights.reduce((left, right) => left + right, 0) || 1;
  const rows = [];
  if (id === 1) {
    rows.push(['作品名称', newNovelDraft.title || '未填写'], ['题材', newNovelDraft.genre || '未填写'],
      ['文风', newNovelDraft.styles || '未填写'], ['核心受众',
        {male: '男频', female: '女频', neutral: '无性别偏向'}[newNovelDraft.audience] || '未选择'],
      ['字数', `${totalWords.toLocaleString()} 字`], ['分卷比例', newNovelDraft.ratio],
      ['改编强度', {reconstruct: '重构', elements: '仅取元素', close: '贴近参考'}[newNovelDraft.adaptationMode] || '重构'],
      ['补充要求', newNovelDraft.requirements || '无']);
  } else if (id === 2) {
    rows.push(['世界观模板', selectedNames('world').join('、') || '未选择'],
      ['剧情模板', selectedNames('plot').join('、') || '未选择'],
      ['融合骨架', newNovelPlotSkeleton
        ? (newNovelPlotSkeletonPassed() ? '已通过阶段验证' : '需要返工') : '未生成'],
      ['关键势力数量', String(newNovelFactions().length || '未生成')],
      ['势力体系检查', newNovelFactionAudit
        ? (newNovelFactionAudit.verdict === 'pass' ? '通过' : '需要修订') : '未检查'],
      ['角色数量', String((newNovelRoster?.characters || []).length || '未生成')],
      ['主角', newNovelProtagonist()?.name || '未选择'],
      ['生命周期规划', newNovelLifecyclePlan ? '已生成' : '未生成']);
  } else if (id === 3) {
    rows.push(['主角', newNovelProtagonist()?.name || '未选择'],
      ['角色数量', String((newNovelRoster?.characters || []).length || '未生成')],
      ['角色模板', selectedNames('character').join('、') || '未选择'],
      ['可用势力', newNovelFactions().map(item => item.name).join('、') || '未生成'],
      ['构造总结', newNovelStageSummaries.character?.summary || '未生成'],
      ['关键点', (newNovelStageSummaries.character?.key_points || []).join('；') || '未生成']);
  } else if (id === 4) {
    rows.push(['主角', newNovelProtagonist()?.name || '未选择'],
      ['世界观模板', selectedNames('world').join('、') || '未选择'],
      ['剧情模板', selectedNames('plot').join('、') || '未选择'],
      ['大纲策略', {guided: '按模板与问询引导', free: '尽量自由生成', strict: '严格按模板结构'}[newNovelDraft.outlineMode] || '引导'],
      ['分卷预算', weights.map((weight, index) => `第${index + 1}卷 ${Math.round(totalWords * weight / weightSum).toLocaleString()} 字`).join('；')],
      ['结构审查', newNovelOutlineAudit
        ? (newNovelOutlineAudit.verdict === 'pass'
          ? `通过（建议 ${(newNovelOutlineAudit.findings || []).length} 项）`
          : `需要重构（必须修正 ${(newNovelOutlineAudit.findings || []).filter(item => item.severity === 'fix').length} 项）`)
        : (newNovelOutlineAuditBusy ? '审查中' : '未审查')],
      ['大纲补充要求', newNovelDraft.outlineNotes || '无'],
      ['构造总结', newNovelStageSummaries.world?.summary || '未生成'],
      ['关键点', (newNovelStageSummaries.world?.key_points || []).join('；') || '未生成']);
  }
  const fullSections = id === 2 ? []
    : id === 3 ? newNovelCharacterDetailContent()
    : id === 4 ? newNovelOutlineDetailContent() : [];
  openAction({
    title: `${stage[1]} · 阶段详情`,
    description: newNovelStage === id ? '以下是当前阶段的完整内容。' : '该阶段已完成，以下内容已确认。',
    submit: '关闭',
    fields: [],
    wide: true,
    extra: stack(...(fullSections.length ? [...fullSections] : []),
      ...(rows.length ? [element('div', {class: 'new-novel-roster-section'}, '阶段信息'),
        ...rows.map(([label, value]) => element('div', {class: 'new-novel-detail-row'},
          element('span', {}, label), element('strong', {}, value)))] : [])),
    send: async () => ({}),
    success: () => '',
    after: async () => {},
  });
  action.classList.add('stage-detail-dialog', 'new-novel-content-dialog');
  $('cancel-action').hidden = true;
}

function openNewNovelRosterDetail(title, content) {
  openAction({
    title,
    description: '完整设定；可关闭后回到势力与角色列表。',
    submit: '关闭',
    fields: [],
    wide: true,
    extra: stack(content),
    send: async () => ({}),
    success: () => '',
    after: async () => {},
  });
  action.classList.add('stage-detail-dialog', 'new-novel-content-dialog');
  $('cancel-action').hidden = true;
}

function openNewNovelFactionDetail(faction) {
  openNewNovelRosterDetail(`势力详情 · ${faction.name || '未命名势力'}`,
    newNovelRosterFactionCard(faction, false, false));
}

function openNewNovelCharacterDetail(character) {
  openNewNovelRosterDetail(`角色详情 · ${character.name || '未命名角色'}`,
    newNovelRosterCard(character,
      character.name === newNovelProtagonistName && newNovelCharacterCanBeProtagonist(character),
      false, false));
}

function newNovelFactionDetailContent() {
  const factions = newNovelFactions();
  if (!factions.length) return [muted('尚未生成关键势力。')];
  return [
    element('div', {class: 'new-novel-roster-section'}, '势力体系检查'),
    ...newNovelFactionAuditContent(factions, false),
    element('div', {class: 'new-novel-roster-section'}, `关键势力 · ${factions.length}`),
    ...factions.map(faction => newNovelRosterFactionCard(faction, false, false)),
  ];
}

function newNovelCharacterDetailContent() {
  const characters = newNovelRoster?.characters || [];
  if (!characters.length) return [muted('尚未生成关键角色。')];
  return [
    element('div', {class: 'new-novel-roster-section'}, `关键角色 · ${characters.length}`),
    ...characters.map(character => newNovelRosterCard(character,
      character.name === newNovelProtagonistName && newNovelCharacterCanBeProtagonist(character), false, false)),
  ];
}

function newNovelOutlineDetailContent() {
  const flow = newNovelOutlineFlow;
  if (!flow) return [muted('尚未生成完整大纲流程图。')];
    const volumes = flow.volumes || [];
    const paths = flow.paths || [];
    return [
    element('div', {class: 'new-novel-roster-section'}, '大纲结构原创性审查'),
    ...newNovelOutlineAuditContent(),
    element('hr', {class: 'rule'}),
    newNovelFlowNodeCard(flow.start, 'start', false),
    element('div', {class: 'new-novel-flow-arrow'}, '↓'),
    ...volumes.map((volume, index) => element('details', {class: 'new-novel-flow-volume', open: true},
      element('summary', {class: 'new-novel-flow-volume-head'},
        element('span', {class: 'new-novel-flow-node-label'}, `第 ${index + 1} 卷`),
        element('strong', {}, volume.title || `第 ${index + 1} 卷`),
        volume.phase ? element('span', {class: 'pill'}, volume.phase) : null),
      element('div', {class: 'new-novel-flow-volume-body'},
        volume.summary ? element('p', {class: 'new-novel-flow-summary'}, volume.summary) : null,
        volume.characters?.length ? element('div', {class: 'new-novel-flow-chars'},
          ...newNovelFlowCharacters(volume.characters)) : null,
        volume.factions?.length ? element('div', {class: 'new-novel-flow-chars'},
          ...newNovelFlowFactions(volume.factions)) : null,
        ...(volume.children || []).map(child => newNovelFlowNodeCard(child, 'beat'))))),
    element('div', {class: 'new-novel-flow-arrow'}, '↓'),
    newNovelFlowNodeCard(flow.end, 'end', false),
    paths.length ? element('details', {class: 'new-novel-flow-paths', open: true},
      element('summary', {}, `角色走向 · ${paths.length} 人`),
      ...paths.map(path => element('div', {class: 'new-novel-flow-path'},
        element('strong', {}, path.name || '未命名角色'),
        element('span', {class: `pill${path.presence === '全程' ? ' protagonist' : ''}`}, path.presence || '阶段'),
        muted(`${(path.volumes || []).join('、') || '出场阶段未注明'}${path.note ? ` · ${path.note}` : ''}`)))) : null,
    flow.summary ? prose(flow.summary) : null,
    flow.key_points?.length ? muted(`大纲关键点：${flow.key_points.join('；')}`) : null,
  ];
}

function newNovelConstructionTabs() {
  const tabs = [
    ['world', '世界观与剧情'],
    ['skeleton', '融合骨架'],
    ['cast', '势力与角色'],
    ['lifecycle', '生命周期'],
  ];
  return element('div', {class: 'new-novel-stage4-tabs'},
    ...tabs.map(([key, label]) => button(label, () => {
      newNovelConstructionTab = key;
      render();
    }, newNovelConstructionTab === key ? 'primary' : 'secondary')));
}

function newNovelConstructionStatusHint() {
  if (!newNovelWorldTemplateReady()) {
    return '请先选择最多 3 个世界观，指定 1 个主世界观；辅助世界观至少保留一个借鉴维度。';
  }
  if (!newNovelSelectedTemplateSnapshots('plot').length) {
    return '请选择至少 1 个剧情模板（可多选）。';
  }
  if (!newNovelPlotSkeleton) return '请在「融合骨架」生成总体剧情骨架。';
  if (!newNovelPlotSkeletonPassed()) return '请先处理融合骨架的必须返工项。';
  if (newNovelCastPlanBusy) return 'AI 正在根据融合骨架分析所需势力、角色与每节点需求。';
  if (newNovelCastPlanError) return `AI 选角分析失败：${newNovelCastPlanError}`;
  if (!newNovelCastPlan) return '等待 AI 根据融合骨架分析势力与角色选角。';
  if (!newNovelFactionStageReady()) return 'AI 正在根据选角计划生成势力，或等待势力体系检查通过。';
  if (!newNovelCharacterStageReady()) return 'AI 正在根据选角计划生成角色；系统会自动确定主角。';
  if (!newNovelLifecyclePlan) return '请完成势力与角色生命周期规划。';
  return '阶段构造完成，可以创建作品并进入创作工作台。';
}

function newNovelConstructionWorldBlock() {
  const worldNames = newNovelSelectedTemplateSnapshots('world').map(item => item.name).filter(Boolean);
  const plotNames = newNovelSelectedTemplateSnapshots('plot').map(item => item.name).filter(Boolean);
  const canGenerate = newNovelWorldTemplateReady() && plotNames.length > 0;
  return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
    element('div', {class: 'new-novel-flow-head'},
      element('div', {class: 'new-novel-flow-heading'},
        element('strong', {}, '世界观与剧情模板'),
        muted(canGenerate ? '输入齐备，可以融合为总体骨架' : '选择世界观与多个剧情模板')),
      actions(button(newNovelPlotSkeleton ? '重新生成融合骨架' : '生成融合骨架', () => {
        newNovelConstructionTab = 'skeleton';
        void refreshNewNovelPlotSkeleton();
      }, 'primary', !canGenerate || newNovelPlotSkeletonBusy || newNovelPlotSkeletonAuditBusy))),
    element('div', {class: 'new-novel-flow-empty'},
      muted(worldNames.length ? `世界观（${worldNames.length}）：${worldNames.join('、')}` : '尚未选择世界观'),
      muted(plotNames.length ? `剧情模板（${plotNames.length}）：${plotNames.join('、')}` : '尚未选择剧情模板')),
    muted('世界观的辅助借鉴维度在主世界观选择弹窗中设置；确认后系统会把作品基础、世界观与多个剧情模板融合成一个总体骨架。'));
}

function newNovelConstructionSkeletonBlock() {
  const auto = !newNovelPlotSkeletonPassed() ? null
    : element('div', {class: 'new-novel-flow-empty'},
      muted(newNovelConstructionReady()
        ? '势力、角色与生命周期已自动生成，可进入「势力与角色」或「生命周期」查看。'
        : '骨架已通过验证，正在或等待根据骨架节点自动匹配势力、角色与生命周期。'));
  return stack(newNovelPlotSkeletonBlock(), auto);
}

function newNovelConstructionCastBlock() {
  if (!newNovelPlotSkeletonPassed()) {
    return element('section', {class: 'new-novel-flow-panel new-novel-skeleton-panel'},
      element('div', {class: 'new-novel-flow-empty'},
        muted('请先在「融合骨架」生成并通过验证；之后会由 AI 根据骨架节点分析并选择合适的势力与角色。')));
  }
  if (!['plan', 'factions', 'characters'].includes(newNovelCastSection)) newNovelCastSection = 'factions';
  const factions = newNovelFactions();
  const characters = newNovelRoster?.characters || [];
  const tabButton = (key, label, count) => button(`${label}${count != null ? ` ${count}` : ''}`, () => {
    newNovelCastSection = key;
    render();
  }, newNovelCastSection === key ? 'primary' : 'secondary');
  return stack(
    element('div', {class: 'new-novel-create-bar'},
      actions(newNovelTemplateCompactPicker('faction', '势力模板'),
        button('AI 选取势力', autoSelectNewNovelFactionTemplates, 'secondary',
          newNovelLoading || newNovelFactionBusy),
        newNovelTemplateCompactPicker('character', '角色模板'),
        button('AI 选取角色', autoSelectNewNovelCharacterTemplates, 'secondary',
          newNovelLoading || newNovelRosterBusy))),
    element('div', {class: 'new-novel-cast-tabs'},
      tabButton('plan', '选角需求'),
      tabButton('factions', '关键势力', factions.length),
      tabButton('characters', '关键角色', characters.length)),
    element('div', {class: 'new-novel-cast-section', hidden: newNovelCastSection !== 'plan'},
      newNovelCastPlanBlock()),
    element('div', {class: 'new-novel-cast-section', hidden: newNovelCastSection !== 'factions'},
      newNovelFactionBlock()),
    element('div', {class: 'new-novel-cast-section', hidden: newNovelCastSection !== 'characters'},
      newNovelRosterBlock()));
}

function newNovelConstructionWorkspace() {
  const available = ['world', 'skeleton', 'cast', 'lifecycle'];
  if (!available.includes(newNovelConstructionTab)) newNovelConstructionTab = 'world';
  const skeletonKey = String(newNovelPlotSkeletonAudit?.skeleton_hash
    || newNovelPlotSkeleton?.summary || '');
  if (newNovelPlotSkeletonPassed() && !newNovelLifecyclePlan && !newNovelLifecycleBusy
      && !newNovelFactionBusy && !newNovelRosterBusy
      && (!newNovelConstructionPreparedKey || newNovelConstructionPreparedKey !== skeletonKey)) {
    queueMicrotask(() => {
      if (!newNovelPlotSkeletonPassed() || newNovelLifecyclePlan || newNovelLifecycleBusy) return;
      if (newNovelFactionStageReady() && newNovelCharacterStageReady()) {
        void refreshNewNovelLifecyclePlan();
      } else {
        void prepareNewNovelConstructionRosters();
      }
    });
  }
  let content;
  if (newNovelConstructionTab === 'skeleton') content = newNovelConstructionSkeletonBlock();
  else if (newNovelConstructionTab === 'cast') content = newNovelConstructionCastBlock();
  else if (newNovelConstructionTab === 'lifecycle') content = newNovelLifecycleBlock();
  else content = newNovelConstructionWorldBlock();
  return stack(
    newNovelStageBar(2, '阶段构造', actions(
      newNovelTemplateCompactPicker('world', '世界观'),
      newNovelTemplateCompactPicker('plot', '剧情模板（可多选）'))),
    newNovelConstructionTab === 'world' ? newNovelSameSourceWarning() : null,
    newNovelConstructionTabs(),
    content,
    element('div', {class: 'new-novel-create-bar'},
      actions(button('上一步', () => newNovelGoStage(1), 'secondary')),
      muted(newNovelConstructionStatusHint()),
      button('确认构造并创建作品', createNovelFromWorkbench, 'primary',
        !newNovelConstructionReady() || state.busy)));
}

function newNovelView() {
  const textInput = (key, placeholder, maxlength = 120) => {
    const input = element('input', {value: newNovelDraft[key], placeholder, maxlength});
    input.addEventListener('input', () => { newNovelDraft[key] = input.value; });
    return input;
  };
  const areaInput = (key, placeholder, rows = 3, maxlength = 3000) => {
    const area = element('textarea', {rows, maxlength, value: newNovelDraft[key], placeholder});
    area.addEventListener('input', () => { newNovelDraft[key] = area.value; });
    return area;
  };
  const choiceButton = (key, label) => element('button', {type: 'button', class: 'new-novel-choice',
    title: `点击选择${label}`, click: () => openNewNovelChoicePicker(key)},
  element('span', {class: 'new-novel-choice-value'}, newNovelDraft[key]),
  element('span', {class: 'new-novel-choice-arrow', 'aria-hidden': 'true'}, '▾'));
  const tagsBox = (() => {
    const options = ['升级流', '群像', '悬疑', '种田', '无敌流', '复仇', '日常', '权谋'];
    return element('div', {class: 'new-novel-tag-options'},
      ...options.map(value => {
        const box = element('input', {type: 'checkbox', checked: newNovelDraft.tags.includes(value)});
        box.addEventListener('change', () => {
          if (box.checked && !newNovelDraft.tags.includes(value)) newNovelDraft.tags.push(value);
          if (!box.checked) newNovelDraft.tags = newNovelDraft.tags.filter(item => item !== value);
        });
        return element('label', {class: 'new-novel-tag-option'}, box, element('span', {}, value));
      }));
  })();
  const audience = element('div', {class: 'new-novel-radio'},
    ...[['male', '男频'], ['female', '女频'], ['neutral', '无性别偏向']].map(([value, label]) => {
      const input = element('input', {type: 'radio', name: 'new-novel-audience', value,
        checked: newNovelDraft.audience === value});
      input.addEventListener('change', () => { if (input.checked) newNovelDraft.audience = value; });
      return element('label', {}, input, element('span', {}, label));
    }));
  const words = element('select', {},
    ...[['80000', '8 万字 · 短篇'], ['300000', '30 万字 · 中篇'], ['600000', '60 万字 · 中长篇'],
      ['1000000', '100 万字 · 长篇'], ['2000000', '200 万字 · 超长篇']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.words === value}, label)));
  words.addEventListener('change', () => { newNovelDraft.words = words.value; });
  const ratio = element('select', {},
    ...[['343', '343 · 30% / 40% / 30%'], ['3223', '3223 · 30% / 20% / 20% / 30%'],
      ['2323', '2323 · 20% / 30% / 20% / 30%'], ['352', '352 · 30% / 50% / 20%']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.ratio === value}, label)));
  ratio.addEventListener('change', () => { newNovelDraft.ratio = ratio.value; });
  const perspective = element('select', {},
    ...[['third', '第三人称'], ['first', '第一人称']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.perspective === value}, label)));
  perspective.addEventListener('change', () => { newNovelDraft.perspective = perspective.value; });
  const outlineMode = element('select', {},
    ...[['guided', '按模板与问询引导'], ['free', '尽量自由生成'], ['strict', '严格按模板结构']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.outlineMode === value}, label)));
  outlineMode.addEventListener('change', () => {
    newNovelDraft.outlineMode = outlineMode.value;
    if (newNovelStage === 4) void refreshNewNovelOutlineFlow();
  });
  const outlineNotes = areaInput('outlineNotes', '例如：第一卷必须在 30 万字内完成第一次大转折', 1);
  outlineNotes.addEventListener('change', () => {
    if (newNovelStage === 4) void refreshNewNovelOutlineFlow();
  });
  const characterMode = element('select', {},
    ...[['auto', '自动（按受众）'], ['single', '单主角核心'], ['dual', '双主角对照'], ['ensemble', '群像推进']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.characterMode === value}, label)));
  characterMode.addEventListener('change', () => {
    newNovelDraft.characterMode = characterMode.value;
    scheduleNewNovelAutoSave();
  });
  const adaptationMode = element('select', {},
    ...[['reconstruct', '重构（推荐）：只借鉴母题与功能，重写事件链'],
      ['elements', '仅取元素：只取少量设定与角色原型'],
      ['close', '贴近参考：保留更多模板结构']].map(([value, label]) =>
      element('option', {value, selected: newNovelDraft.adaptationMode === value}, label)));
  adaptationMode.addEventListener('change', () => {
    newNovelDraft.adaptationMode = adaptationMode.value;
    if (newNovelOutlineFlow) {
      clearNewNovelOutlineAudit();
      newNovelCompleted.delete(4);
    }
    scheduleNewNovelAutoSave();
  });

  if (!newNovelDraft.genre) newNovelDraft.genre = '东方玄幻';
  if (!newNovelDraft.styles) newNovelDraft.styles = '平实自然';
  const basicDone = Boolean(newNovelDraft.title.trim() && newNovelDraft.genre.trim() && newNovelDraft.styles.trim());
  const weights = [...newNovelDraft.ratio].map(Number);
  const totalWords = Number(newNovelDraft.words) || 0;
  const weightSum = weights.reduce((left, right) => left + right, 0) || 1;
  const budgets = weights.map((weight, index) => ({
    number: index + 1,
    words: Math.round(totalWords * weight / weightSum),
  }));

  const basics = stack(
    newNovelField('作品名称', textInput('title', '例如：星星点灯', 120)),
    newNovelField('核心受众', audience),
    newNovelField('小说题材', choiceButton('genre', '小说题材')),
    newNovelField('文风', choiceButton('styles', '文风')),
    newNovelField('标签', tagsBox),
    element('div', {class: 'new-novel-two'},
      newNovelField('写作视角', perspective),
    newNovelField('全书字数', words)),
    newNovelField('分卷比例', ratio, '只影响分卷预算，不限制实际写作。'),
    newNovelField('改编强度', adaptationMode,
      '「重构」只借鉴模板功能与母题；同源模板较多时建议保持「重构」。'),
    newNovelField('一句话故事 / 额外要求', areaInput('requirements', '主角是谁、要做什么、最大的阻碍是什么；也可以留空')));

  const stageWorkspace = () => {
    if (newNovelStage === 1) {
      return stack(basics, element('div', {class: 'new-novel-create-bar'},
        muted(`作品基础 ${basicDone ? '已完成' : '待填写'}`),
        button('下一步：阶段构造', () => newNovelGoStage(2), 'primary')));
    }
    if (newNovelStage === 2) return newNovelConstructionWorkspace();
    if (newNovelStage === 2) {
      const worldReady = newNovelWorldTemplateReady();
      return stack(
        newNovelStageBar(2, '关键势力构造', actions(
          newNovelTemplateCompactPicker('world', '世界观'),
          newNovelTemplateCompactPicker('faction', '势力模板'),
          button('自动选取势力', autoSelectNewNovelFactionTemplates, 'secondary',
            newNovelLoading || newNovelFactionBusy))),
        newNovelSameSourceWarning(),
        element('div', {class: 'new-novel-flow-split'},
          newNovelChatBlock('faction', '关键势力构造'),
          newNovelFactionBlock()),
        element('div', {class: 'new-novel-create-bar'},
          actions(button('上一步', () => newNovelGoStage(1), 'secondary')),
            !worldReady ? muted('请先选择主世界观；辅助世界观至少保留一个借鉴维度。')
            : !newNovelFactionRoster || newNovelFactionBusy ? muted('正在生成关键势力，完成后会自动检查。')
            : newNovelFactionAuditError ? muted(`势力体系检查失败：${newNovelFactionAuditError}，请点击「重新检查」。`)
            : newNovelFactionAuditBusy || !newNovelFactionAudit ? muted('正在检查势力体系…')
            : newNovelFactionAudit.verdict !== 'pass' ? muted('请先按检查意见修订势力，必须修正项全部解决后才能进入角色构造。')
            : null,
          button('下一步：关键角色构造', () => newNovelGoStage(3), 'primary',
            !newNovelFactionStageReady())));
    }
    if (newNovelStage === 3) {
      return stack(
        newNovelStageBar(3, '关键角色构造', actions(
          newNovelTemplateCompactPicker('character', '角色模板'),
          button('自动选取角色', autoSelectNewNovelCharacterTemplates, 'secondary',
            newNovelLoading || newNovelRosterBusy))),
        newNovelSameSourceWarning(),
        element('div', {class: 'new-novel-flow-split'},
          newNovelChatBlock('character', '关键角色构造'),
          newNovelRosterBlock()),
        element('div', {class: 'new-novel-create-bar'},
          actions(button('上一步', () => newNovelGoStage(2), 'secondary')),
          !newNovelProtagonistTemplateSelected()
            ? muted('请先选择至少 1 个角色模板；系统会自动确定 1 位主角。')
            : !newNovelRoster || newNovelRosterBusy ? muted('正在根据角色模板与关键势力生成角色。')
            : !newNovelProtagonist() ? muted('系统会自动确定 1 位主角，再进入剧情骨架构造。') : null,
          button('下一步：剧情骨架', () => newNovelGoStage(4), 'primary',
            !newNovelCharacterStageReady())));
    }
    if (newNovelStage === 4) {
      const worldName = newNovelWorldLabel();
      const skeletonGate = newNovelSkeletonGateSatisfied();
      if (newNovelStage4Tab === 'outline' && !skeletonGate) newNovelStage4Tab = 'skeleton';
      const activeTab = newNovelStage4Tab === 'outline' ? 'outline' : 'skeleton';
      const tabs = element('div', {class: 'new-novel-stage4-tabs'},
        button('剧情骨架', () => { newNovelStage4Tab = 'skeleton'; render(); },
          activeTab === 'skeleton' ? 'primary' : 'secondary'),
        button('分卷大纲', () => {
          if (!newNovelSkeletonGateSatisfied()) {
            notify('请先通过前期/中期/后期三阶段剧情骨架验证，再进入分卷大纲。', 'error');
            return;
          }
          newNovelStage4Tab = 'outline';
          render();
        }, activeTab === 'outline' ? 'primary' : 'secondary', !skeletonGate));
      const stageHead = stack(
        newNovelStageBar(4, '剧情骨架与大纲构造', actions(
          element('span', {class: 'muted', title: '世界观模板在关键势力构造阶段选择'}, `世界观：${worldName}`),
      newNovelTemplateCompactPicker('plot', '剧情模板（可多选）'))),
        newNovelSameSourceWarning(),
        tabs);
      if (activeTab === 'skeleton') {
        return stack(
          stageHead,
          newNovelPlotSkeletonBlock(),
          element('div', {class: 'new-novel-create-bar'},
            actions(button('上一步', () => newNovelGoStage(3), 'secondary')),
            muted(newNovelPlotSkeleton
              ? (newNovelPlotSkeletonPassed() ? '三阶段验证通过，可进入分卷大纲。'
                : '请先处理需要返工的阶段，全部通过后才能进入分卷大纲。')
              : '生成剧情骨架后会自动审查前期/中期/后期。'),
            button('进入分卷大纲', () => { newNovelStage4Tab = 'outline'; render(); }, 'primary',
              !newNovelPlotSkeletonPassed() || newNovelPlotSkeletonBusy || newNovelPlotSkeletonAuditBusy)));
      }
      return stack(
        stageHead,
        element('div', {class: 'new-novel-two'},
          newNovelField('大纲策略', outlineMode),
          newNovelField('大纲补充要求', outlineNotes)),
        element('div', {class: 'new-novel-flow-split'},
          newNovelChatBlock('world', '世界观与完整大纲'),
          newNovelOutlineFlowBlock()),
        element('div', {class: 'new-novel-create-bar'},
          actions(button('上一步', () => newNovelGoStage(3), 'secondary')),
          !newNovelOutlineTemplatesReady() ? muted(newNovelWorldTemplateReady()
    ? '请先在阶段顶部选择至少 1 个剧情模板。'
    : '请先在关键势力构造阶段选择主世界观并设置辅助借鉴维度，再在阶段顶部选择至少 1 个剧情模板。')
            : !newNovelOutlineFlow ? muted('流程图会随角色、模板与对话更新；完整大纲生成并通过结构审查后即可创建作品。')
            : newNovelOutlineBusy ? muted('正在生成完整大纲流程图…')
            : newNovelOutlineAuditError ? muted(`大纲结构审查失败：${newNovelOutlineAuditError}，请点击「重新审查」。`)
            : newNovelOutlineAuditBusy || !newNovelOutlineAudit ? muted('正在审查大纲结构原创性…')
            : newNovelOutlineAudit.verdict !== 'pass'
              ? muted('请先按结构审查意见重构大纲，必须修正项全部解决后才能创建作品。')
              : null,
          button('创建并进入世界观向导', createNovelFromWorkbench, 'primary',
            !newNovelOutlineFlow || newNovelOutlineBusy || !newNovelOutlineTemplatesReady()
              || newNovelOutlineAuditBusy || !newNovelOutlineAudit
              || newNovelOutlineAudit.verdict !== 'pass' || Boolean(newNovelOutlineAuditError)
              || !newNovelSkeletonGateSatisfied())));
    }
    return stack();
  };

  const stageDone = id => newNovelStageDone(id, basicDone);

  const left = panel('阶段进度', element('div', {class: 'new-novel-scroll'}, stack(
    muted('先填写作品基础，再进入唯一的「阶段构造」：选择世界观与多个剧情模板，生成融合骨架后自动匹配势力、角色与生命周期。'),
    element('div', {class: 'new-novel-stages'}, ...NEW_NOVEL_STAGES.map(([id, title, desc]) => {
      const done = stageDone(id);
      return element('button', {type: 'button', class: `new-novel-stage-row${id === newNovelStage ? ' current' : ''}${done ? ' done' : ''}`,
        click: () => {
          if (id < newNovelStage) { newNovelStage = id; render(); }
          else newNovelGoStage(id);
        }},
        element('span', {class: 'new-novel-stage-no'}, done ? '✓' : String(id)),
        element('span', {}, element('strong', {}, title), muted(desc)));
    })) ,
    element('div', {class: 'new-novel-progress-mini'},
      muted(`已完成 ${NEW_NOVEL_STAGES.filter(([id]) => stageDone(id)).length} / ${NEW_NOVEL_STAGES.length}`))
  )));

  const stage = stageWorkspace();
  const stageFooter = stage.querySelector(':scope > .new-novel-create-bar');
  if (stageFooter) stageFooter.remove();
  const center = panel('工作空间', element('div', {class: 'new-novel-center'},
    element('div', {class: 'new-novel-scroll'}, stack(
      newNovelStage !== 1 ? null : element('div', {class: 'new-novel-stage-title'},
        element('p', {class: 'eyebrow'}, `阶段 ${newNovelStage} / ${NEW_NOVEL_STAGES.length}`),
        element('h3', {}, NEW_NOVEL_STAGES.find(([id]) => id === newNovelStage)?.[1])),
      stage)),
    stageFooter));

  const completedStages = NEW_NOVEL_STAGES.filter(([id]) => stageDone(id));
  const right = panel('已完成阶段', element('div', {class: 'new-novel-scroll'}, stack(
    muted(completedStages.length ? '点击卡片查看阶段详情。' : '还没有已完成的阶段。完成当前阶段后，这里会出现阶段卡片。'),
    element('div', {class: 'new-novel-done-list'},
      ...completedStages.map(([id, title, desc]) => element('button', {type: 'button', class: 'new-novel-done-card',
        click: () => openNewNovelStageDetail(id)},
        element('span', {class: 'new-novel-done-check'}, '✓'),
        element('span', {class: 'new-novel-done-copy'}, element('strong', {}, title), muted(desc)),
        element('span', {class: 'new-novel-done-arrow'}, '›'))))
  )));

  const chatStage = [2, 3, 4].includes(newNovelStage);
  return element('div', {class: `new-novel-page${chatStage ? ' chat-stage' : ''}`},
    element('div', {class: 'new-novel-page-head'},
      element('div', {}, element('p', {class: 'eyebrow'}, '新建小说'), element('h2', {}, '先定基础，再进工作台'),
        element('p', {class: 'muted', id: 'new-novel-draft-state'},
          newNovelDraftId ? `草稿已保存（#${newNovelDraftId}）` : '尚未保存草稿，可在任意阶段点「保存草稿」')),
      actions(
        button(newNovelSaveBusy ? '正在保存…' : '保存草稿', () => void saveNewNovelDraft(), 'primary', newNovelSaveBusy || state.busy),
        button('草稿箱', openNovelDraftBox, 'secondary'),
        button('返回项目书架', openLibrary, 'secondary'))),
    element('div', {class: 'new-novel-grid'}, left, center, right));
}

async function createNovelFromWorkbench() {
  const title = newNovelDraft.title.trim();
  const genre = newNovelDraft.genre.trim();
  const styles = newNovelDraft.styles.trim();
  if (!title) { notify('请填写作品名称。', 'error'); return; }
  if (!genre) { notify('请填写小说题材。', 'error'); return; }
  if (!styles) { notify('请填写文风。', 'error'); return; }
  if (!newNovelConstructionReady()) {
    notify(newNovelConstructionStatusHint(), 'error');
    return;
  }
  if (state.busy) return;
  state.busy = true;
  if (newNovelAutoSaveTimer) { clearTimeout(newNovelAutoSaveTimer); newNovelAutoSaveTimer = null; }
  render();
  try {
    const words = Number(newNovelDraft.words) || 0;
    const targetLength = words <= 80000 ? '短篇' : words <= 300000 ? '中篇' : words <= 600000 ? '中长篇' : '长篇';
    const stageSummary = kind => {
      const summary = newNovelStageSummaries[kind];
      if (!summary) return null;
      return {
        summary: summary.summary || '',
        key_points: Array.isArray(summary.key_points)
          ? summary.key_points.filter(point => typeof point === 'string') : [],
      };
    };
    const protagonist = newNovelProtagonist();
    const protagonistGoal = protagonist
      ? `${protagonist.name}：${protagonist.motivation || ''}${protagonist.conflict ? `；核心冲突：${protagonist.conflict}` : ''}`
        .slice(0, 500)
      : (newNovelStageSummaries.character?.summary || '待在世界观向导中确定').slice(0, 500);
    const response = await api('/novel-assistant/new-novel/projects', {method: 'POST', data: {
      project: {
        title,
        genre: genre.slice(0, 80),
        setting: (newNovelStageSummaries.world?.summary || newNovelPlotSkeleton?.summary
          || '待在世界观向导中确认').slice(0, 500),
        tone: styles.slice(0, 200),
        target_length: targetLength,
        target_word_count: words,
        volume_ratio: newNovelDraft.ratio,
        premise: [newNovelDraft.requirements.trim(), newNovelDraft.tags.length ? `标签：${newNovelDraft.tags.join('、')}` : '']
          .filter(Boolean).join('\n').slice(0, 5000),
        protagonist_goal: protagonistGoal,
        protagonist_mode: newNovelProtagonistMode(),
      },
      template_refs: {
        world_ids: [...newNovelSelected.world].map(Number).filter(Number.isFinite),
        character_ids: [...newNovelSelected.character].map(Number).filter(Number.isFinite),
        plot_ids: [...newNovelSelected.plot].map(Number).filter(Number.isFinite),
        faction_ids: [...newNovelSelected.faction].map(Number).filter(Number.isFinite),
      },
      stage_constructs: {
        world: stageSummary('world'),
        faction: stageSummary('faction'),
        character: stageSummary('character'),
        plot: stageSummary('plot') || stageSummary('world'),
        outline_mode: newNovelDraft.outlineMode,
        outline_notes: newNovelDraft.outlineNotes,
        perspective: newNovelDraft.perspective,
        audience: newNovelDraft.audience,
        character_mode: newNovelDraft.characterMode || 'auto',
        plot_skeleton: newNovelPlotSkeleton,
        factions: newNovelFactions(),
        characters: newNovelRoster?.characters || [],
        lifecycle_plan: newNovelLifecyclePlan,
      },
      draft_id: newNovelDraftId || null,
    }});
    const project = response.project;
    state.projects = [project, ...(state.projects || []).filter(item => item.id !== project.id)];
    newNovelDraftId = null;
    notify('作品已创建，已带入新建阶段构造，继续完成世界观种子。', '', 3000);
    await openProject(project.id);
    await openWorkshop();
  } catch (error) {
    notify(`创建失败：${error.message}`, 'error');
  } finally {
    state.busy = false;
    render();
  }
}

function newNovelDraftPayload() {
  const chats = {};
  const summaries = {};
  for (const kind of ['world', 'faction', 'character', 'plot']) {
    chats[kind] = newNovelChat[kind].map(({role, content}) => ({role, content}));
    const summary = newNovelStageSummaries[kind];
    summaries[kind] = summary ? {
      summary: summary.summary || '',
      key_points: Array.isArray(summary.key_points) ? [...summary.key_points] : [],
    } : null;
  }
  return {
    draft: {
      title: newNovelDraft.title,
      genre: newNovelDraft.genre,
      styles: newNovelDraft.styles,
      tags: [...newNovelDraft.tags],
      audience: newNovelDraft.audience,
      perspective: newNovelDraft.perspective,
      words: newNovelDraft.words,
      ratio: newNovelDraft.ratio,
      requirements: newNovelDraft.requirements,
      outline_notes: newNovelDraft.outlineNotes,
      outline_mode: newNovelDraft.outlineMode,
      character_mode: newNovelDraft.characterMode || 'auto',
      adaptation_mode: newNovelDraft.adaptationMode || 'reconstruct',
    },
    stage: newNovelStage,
    flow_version: 5,
    completed_stages: [...newNovelCompleted].filter(id => id >= 1 && id <= 2).sort((a, b) => a - b),
    selected: {
      world_ids: [...newNovelSelected.world].map(Number).filter(Number.isFinite),
      character_ids: [...newNovelSelected.character].map(Number).filter(Number.isFinite),
      plot_ids: [...newNovelSelected.plot].map(Number).filter(Number.isFinite),
      faction_ids: [...newNovelSelected.faction].map(Number).filter(Number.isFinite),
    },
    chats,
    summaries,
    chat_input: newNovelChatDraft,
    faction_roster: newNovelFactionRoster,
    faction_audit: newNovelFactionAudit,
    character_roster: newNovelRoster,
    plot_skeleton: newNovelPlotSkeleton,
    plot_skeleton_audit: newNovelPlotSkeletonAudit,
    lifecycle_plan: newNovelLifecyclePlan,
    cast_plan: newNovelCastPlan,
    outline_flow: newNovelOutlineFlow,
    outline_audit: newNovelOutlineAudit,
    world_borrow: Object.fromEntries(Object.entries(newNovelWorldBorrow)
      .map(([key, value]) => [key, [...value]])),
    protagonist_name: newNovelProtagonistName,
    outline_start: newNovelFlowStart,
    outline_end: newNovelFlowEnd,
  };
}

function applyNewNovelDraftPayload(payload = {}) {
  const fields = payload.draft || {};
  Object.assign(newNovelDraft, {
    title: fields.title || '',
    genre: fields.genre || '',
    styles: fields.styles || '',
    tags: Array.isArray(fields.tags) ? fields.tags.filter(tag => typeof tag === 'string') : [],
    audience: ['male', 'female', 'neutral'].includes(fields.audience) ? fields.audience : 'neutral',
    perspective: fields.perspective === 'first' ? 'first' : 'third',
    words: fields.words || '1000000',
    ratio: fields.ratio || '343',
    requirements: fields.requirements || '',
    worldNotes: '',
    characterNotes: '',
    outlineNotes: fields.outline_notes || '',
    plotNotes: '',
    outlineMode: ['guided', 'free', 'strict'].includes(fields.outline_mode) ? fields.outline_mode : 'guided',
    characterMode: ['auto', 'single', 'dual', 'ensemble'].includes(fields.character_mode) ? fields.character_mode : 'auto',
    adaptationMode: ['reconstruct', 'elements', 'close'].includes(fields.adaptation_mode)
      ? fields.adaptation_mode : 'reconstruct',
  });
  const flowVersion = Number(payload.flow_version) || 1;
  newNovelFlowVersion = 5;
  newNovelStage = normalizeNewNovelStage(payload.stage, flowVersion);
  newNovelCompleted.clear();
  for (const id of payload.completed_stages || []) {
    const stage = Number(id);
    if (!Number.isInteger(stage)) continue;
    const normalized = normalizeNewNovelCompletedStage(stage, flowVersion);
    if (normalized && normalized >= 1 && normalized <= 2) newNovelCompleted.add(normalized);
  }
  const selected = payload.selected || {};
  for (const kind of ['world', 'faction', 'character', 'plot']) {
    newNovelSelected[kind] = new Set((selected[`${kind}_ids`] || []).map(String));
    const turns = (payload.chats || {})[kind];
    newNovelChat[kind] = Array.isArray(turns) ? turns.filter(turn =>
      turn && (turn.role === 'user' || turn.role === 'assistant') && typeof turn.content === 'string')
      .map(turn => ({role: turn.role, content: turn.content})) : [];
    const summary = (payload.summaries || {})[kind];
    if (summary && typeof summary.summary === 'string') {
      newNovelStageSummaries[kind] = {
        summary: summary.summary,
        key_points: Array.isArray(summary.key_points) ? summary.key_points.filter(point => typeof point === 'string') : [],
      };
    } else delete newNovelStageSummaries[kind];
  }
  newNovelSelected.faction = new Set((selected.faction_ids || []).map(String));
  newNovelWorldBorrow = {};
  for (const [key, value] of Object.entries(payload.world_borrow || {})) {
    if (Array.isArray(value)) newNovelWorldBorrow[String(key)] = value.map(String);
  }
  ensureNewNovelWorldBorrowDefaults();
  newNovelChatDraft = typeof payload.chat_input === 'string' ? payload.chat_input : '';
  newNovelChatBusy = false;
  newNovelSummaryBusy = false;
  newNovelChatToken += 1;
  const storedFactionRoster = payload.faction_roster && Array.isArray(payload.faction_roster.factions)
    ? payload.faction_roster : null;
  const storedCharacterRoster = payload.character_roster && Array.isArray(payload.character_roster.characters)
    ? payload.character_roster : null;
  if (storedFactionRoster) {
    newNovelFactionRoster = storedFactionRoster;
  } else if (storedCharacterRoster && Array.isArray(storedCharacterRoster.factions)
      && storedCharacterRoster.factions.length) {
    newNovelFactionRoster = {
      factions: storedCharacterRoster.factions,
      summary: storedCharacterRoster.summary || '',
      key_points: Array.isArray(storedCharacterRoster.key_points) ? storedCharacterRoster.key_points : [],
    };
  } else {
    newNovelFactionRoster = null;
  }
  newNovelFactionAudit = payload.faction_audit && Array.isArray(payload.faction_audit.findings)
    ? payload.faction_audit : null;
  if (newNovelFactionRoster && !newNovelStageSummaries.faction) {
    newNovelStageSummaries.faction = {
      summary: newNovelFactionRoster.summary || '',
      key_points: Array.isArray(newNovelFactionRoster.key_points) ? [...newNovelFactionRoster.key_points] : [],
    };
  }
  newNovelRoster = storedCharacterRoster ? {
    characters: storedCharacterRoster.characters,
    summary: storedCharacterRoster.summary || '',
    key_points: Array.isArray(storedCharacterRoster.key_points) ? storedCharacterRoster.key_points : [],
  } : null;
  newNovelPlotSkeleton = payload.plot_skeleton && Array.isArray(payload.plot_skeleton.phases)
    ? payload.plot_skeleton : null;
  newNovelPlotSkeletonAudit = payload.plot_skeleton_audit && Array.isArray(payload.plot_skeleton_audit.findings)
    ? payload.plot_skeleton_audit : null;
  newNovelLifecyclePlan = payload.lifecycle_plan && Array.isArray(payload.lifecycle_plan.factions)
    ? payload.lifecycle_plan : null;
  newNovelCastPlan = payload.cast_plan && Array.isArray(payload.cast_plan.nodes)
    ? payload.cast_plan : null;
  newNovelCastSection = 'factions';
  newNovelFactionPage = 1;
  newNovelCharacterPage = 1;
  newNovelOutlineFlow = payload.outline_flow && Array.isArray(payload.outline_flow.volumes)
    ? payload.outline_flow : null;
  newNovelOutlineAudit = payload.outline_audit && Array.isArray(payload.outline_audit.findings)
    ? payload.outline_audit : null;
  newNovelStage4Tab = newNovelPlotSkeleton ? 'skeleton'
    : newNovelOutlineFlow ? 'outline' : 'skeleton';
  newNovelConstructionTab = !newNovelPlotSkeleton ? 'world'
    : !newNovelPlotSkeletonPassed() ? 'skeleton'
      : !(newNovelFactionRoster && newNovelRoster) ? 'cast'
        : 'lifecycle';
  const savedProtagonist = newNovelRoster && typeof payload.protagonist_name === 'string'
    ? payload.protagonist_name : '';
  const rosterCharacters = newNovelRoster?.characters || [];
  newNovelProtagonistName = savedProtagonist && rosterCharacters.some(item =>
    item.name === savedProtagonist && newNovelCharacterCanBeProtagonist(item)) ? savedProtagonist : '';
  if (!newNovelProtagonistName) {
    const autoProtagonist = rosterCharacters.find(item => item.is_protagonist)
      || rosterCharacters.find(item => newNovelCharacterCanBeProtagonist(item))
      || rosterCharacters[0];
    newNovelProtagonistName = autoProtagonist?.name || '';
  }
  newNovelFlowStart = typeof payload.outline_start === 'string' ? payload.outline_start : '';
  newNovelFlowEnd = typeof payload.outline_end === 'string' ? payload.outline_end : '';
  newNovelRosterBusy = false;
  newNovelOutlineBusy = false;
  newNovelPlotSkeletonBusy = false;
  resetNewNovelPlotSkeletonProcess();
  newNovelPlotSkeletonAuditBusy = false;
  newNovelPlotSkeletonError = '';
  newNovelPlotSkeletonAuditError = '';
  newNovelLifecycleBusy = false;
  newNovelLifecycleError = '';
  newNovelCastPlanBusy = false;
  newNovelCastPlanError = '';
  newNovelRosterError = '';
  newNovelOutlineError = '';
  newNovelOutlineAuditBusy = false;
  newNovelOutlineAuditError = '';
  newNovelRosterToken += 1;
  newNovelOutlineToken += 1;
  newNovelPlotSkeletonToken += 1;
  newNovelPlotSkeletonAuditToken += 1;
  newNovelOutlineAuditToken += 1;
  newNovelFactionBusy = false;
  newNovelFactionAuditBusy = false;
  newNovelFactionError = '';
  newNovelFactionAuditError = '';
  newNovelFactionToken += 1;
  newNovelFactionAuditToken += 1;
  newNovelLifecycleToken += 1;
  newNovelCastPlanToken += 1;
  newNovelConstructionPreparedKey = '';
  newNovelLoading = false;
  newNovelSaveBusy = false;
}

function scheduleNewNovelAutoSave() {
  if (newNovelAutoSaveTimer) clearTimeout(newNovelAutoSaveTimer);
  newNovelAutoSaveTimer = setTimeout(() => {
    newNovelAutoSaveTimer = null;
    if (state.screen === 'new-novel' && !newNovelSaveBusy && !state.busy) {
      void saveNewNovelDraft(true);
    }
  }, 1200);
}

async function saveNewNovelDraft(silent = false) {
  const manual = !silent;
  if (newNovelSaveBusy || state.busy) return;
  newNovelSaveBusy = true;
  if (manual) render();
  try {
    const payload = newNovelDraftPayload();
    let result;
    try {
      result = newNovelDraftId
        ? await api(`/novel-assistant/drafts/${newNovelDraftId}`, {method: 'PUT', data: payload})
        : await api('/novel-assistant/drafts', {method: 'POST', data: payload});
    } catch (error) {
      if (!newNovelDraftId || error.status !== 404) throw error;
      // 服务端草稿已被删除时，重新保存为一份新草稿。
      result = await api('/novel-assistant/drafts', {method: 'POST', data: payload});
    }
    newNovelDraftId = result.item.id;
    const stateLabel = $('new-novel-draft-state');
    if (stateLabel) stateLabel.textContent = `草稿已保存（#${newNovelDraftId}）`;
    if (manual) notify(`草稿已保存（阶段 ${newNovelStage} / ${NEW_NOVEL_STAGES.length}），可在「草稿箱」续接。`, '', 3000);
  } catch (error) {
    notify(`草稿保存失败：${error.message}`, 'error');
  } finally {
    newNovelSaveBusy = false;
    if (manual && state.screen === 'new-novel') render();
  }
}

async function resumeNewNovelDraft(draftId) {
  if (state.busy) return;
  state.busy = true;
  render();
  try {
    const result = await api(`/novel-assistant/drafts/${draftId}`);
    await loadNewNovelTemplates();
    applyNewNovelDraftPayload(result.item.payload || {});
    newNovelDraftId = result.item.id;
    state.screen = 'new-novel';
    notify(`已继续草稿：${result.item.title || '未命名草稿'}`, '', 3000);
  } catch (error) {
    notify(`草稿读取失败：${error.message}`, 'error');
  } finally {
    state.busy = false;
    render();
  }
}

function novelDraftStageLabel(stage) {
  return NEW_NOVEL_STAGES.find(([id]) => id === Number(stage))?.[1] || '未知阶段';
}

async function openNovelDraftBox() {
  let items = [];
  let loading = true;
  let failed = '';
  let deleting = false;
  let page = 1;
  const pageSize = 6;
  const selected = new Set();
  const list = element('div', {class: 'novel-draft-list'});
  const pager = element('div', {class: 'novel-draft-pager'});
  const selectAll = element('input', {type: 'checkbox'});
  const count = element('span', {class: 'muted'}, '已选 0 个');
  const batchDelete = button('批量删除', () => void deleteDrafts([...selected]), 'secondary', true);
  const toolbar = element('div', {class: 'novel-draft-toolbar'},
    element('label', {class: 'novel-draft-select-all'}, selectAll, '全选当前'),
    count,
    batchDelete);
  const pageItems = () => {
    const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
    page = Math.min(Math.max(1, page), totalPages);
    return items.slice((page - 1) * pageSize, page * pageSize);
  };
  const syncControls = () => {
    const visible = pageItems();
    const chosenOnPage = visible.filter(item => selected.has(String(item.id))).length;
    selectAll.checked = Boolean(visible.length) && chosenOnPage === visible.length;
    selectAll.indeterminate = chosenOnPage > 0 && chosenOnPage < visible.length;
    count.textContent = `已选 ${selected.size} 个 · 共 ${items.length} 份`;
    selectAll.disabled = Boolean(deleting) || !visible.length;
    batchDelete.disabled = Boolean(deleting) || selected.size === 0;
  };
  const draw = () => {
    toolbar.hidden = loading || Boolean(failed) || !items.length;
    if (loading) { list.replaceChildren(muted('正在读取草稿…')); pager.hidden = true; pager.replaceChildren(); syncControls(); return; }
    if (failed) { list.replaceChildren(muted(`草稿读取失败：${failed}`)); pager.hidden = true; pager.replaceChildren(); syncControls(); return; }
    if (!items.length) {
      list.replaceChildren(empty('还没有保存的草稿', '在新建小说的任意阶段点「保存草稿」，之后可以从这里续接。'));
      pager.hidden = true;
      pager.replaceChildren();
      syncControls();
      return;
    }
    const visible = pageItems();
    const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
    list.replaceChildren(...visible.map(item => element('div', {class: 'novel-draft-row'},
      element('label', {class: 'novel-draft-select'},
        (() => {
          const id = String(item.id);
          const box = element('input', {type: 'checkbox', checked: selected.has(id),
            'aria-label': `选择草稿：${item.title || '未命名草稿'}`});
          box.addEventListener('change', () => {
            if (box.checked) selected.add(id);
            else selected.delete(id);
            syncControls();
          });
          return box;
        })(),
        element('span', {class: 'novel-draft-copy'},
          element('strong', {}, item.title || '未命名草稿'),
          muted(`阶段 ${normalizeNewNovelStage(item.stage, item.flow_version)} / 4 · ${novelDraftStageLabel(normalizeNewNovelStage(item.stage, item.flow_version))} · 更新于 ${new Date(item.updated_at).toLocaleString()}`))),
      actions(
        button('继续编辑', () => closeActionThen(() => void resumeNewNovelDraft(item.id)), 'primary'),
        button('删除', () => void deleteDrafts([item.id]), 'secondary', Boolean(deleting))))));
    pager.hidden = totalPages <= 1;
    pager.replaceChildren(localPaging(page, totalPages, next => { page = next; draw(); }) || element('span', {}));
    syncControls();
  };
  const refresh = async () => {
    loading = true;
    failed = '';
    draw();
    try {
      const data = await api('/novel-assistant/drafts', {filters: {limit: 100}});
      items = data.items || [];
      const ids = new Set(items.map(item => String(item.id)));
      for (const id of [...selected]) {
        if (!ids.has(id)) selected.delete(id);
      }
    } catch (error) {
      failed = error.message;
    } finally {
      loading = false;
      draw();
    }
  };
  const deleteDrafts = async draftIds => {
    if (deleting || !draftIds.length) return;
    const message = draftIds.length === 1
      ? '删除这份草稿？删除后不可恢复。'
      : `删除选中的 ${draftIds.length} 份草稿？删除后不可恢复。`;
    if (!window.confirm(message)) return;
    deleting = true;
    draw();
    const deletedIds = [];
    let failedCount = 0;
    try {
      const queue = [...draftIds];
      while (queue.length) {
        const batch = queue.splice(0, 6);
        const results = await Promise.allSettled(batch.map(async id => {
          await api(`/novel-assistant/drafts/${id}`, {method: 'DELETE'});
          return id;
        }));
        for (const result of results) {
          if (result.status === 'fulfilled') {
            deletedIds.push(result.value);
            selected.delete(String(result.value));
          } else {
            failedCount += 1;
          }
        }
      }
      if (deletedIds.some(id => String(id) === String(newNovelDraftId))) {
        newNovelDraftId = null;
        if (state.screen === 'new-novel') render();
      }
      notify(failedCount
        ? `已删除 ${deletedIds.length} 份草稿，${failedCount} 份删除失败。`
        : `已删除 ${deletedIds.length} 份草稿。`, failedCount ? 'error' : '');
    } finally {
      deleting = false;
      await refresh();
    }
  };
  openAction({
    title: '新建小说草稿箱',
    description: '保存过的新建小说进度；点「继续编辑」可接着写，也可勾选多份草稿批量删除。',
    submit: '关闭',
    fields: [],
    wide: true,
    extra: stack(toolbar, list, pager),
    send: async () => ({}),
    success: () => '',
    after: async () => {},
  });
  selectAll.addEventListener('change', () => {
    for (const item of pageItems()) {
      if (selectAll.checked) selected.add(String(item.id));
      else selected.delete(String(item.id));
    }
    draw();
  });
  $('cancel-action').hidden = true;
  action.classList.add('stage-detail-dialog');
  draw();
  await refresh();
}

function openWizard() {
  if (state.busy) return;
  openNewNovelWorkbench();
}

// —— TXT 导入：书名/作者/简介/分卷/章节 ——

async function readNovelTextFile(file) {
  const buffer = await file.arrayBuffer();
  for (const encoding of ['utf-8', 'gb18030']) {
    try {
      return new TextDecoder(encoding, {fatal: true}).decode(buffer);
    } catch {
      // 换下一种编码再试
    }
  }
  return new TextDecoder('utf-8').decode(buffer);
}

function importNovelDialog() {
  if (state.busy) return;
  const picker = element('input', {type: 'file', accept: '.txt,text/plain'});
  picker.hidden = true;
  picker.addEventListener('change', async () => {
    const file = picker.files?.[0];
    picker.remove();
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) {
      notify('文件超过 25 MB，请按卷拆分后再导入。', 'error');
      return;
    }
    notify('正在解析 TXT…');
    try {
      const text = await readNovelTextFile(file);
      const preview = await api('/writing/imports/preview', {method: 'POST',
        data: {filename: file.name, text}});
      importPreviewDialog(preview, file.name, text);
    } catch (error) {
      notify(`解析失败：${error.message}`, 'error');
    }
  });
  document.body.append(picker);
  picker.click();
}

function importPreviewDialog(preview, filename, text) {
  const intro = String(preview.intro || '').trim();
  const warnings = (preview.warnings || []).slice(0, 4);
  const description = [
    `识别到 ${preview.chapter_count} 章、约 ${Number(preview.total_chars || 0).toLocaleString()} 字、` +
      `${(preview.volumes || []).length} 个分卷。导入后正文按章保存，可继续写、拆分或做一致性核对。`,
    intro ? `原书简介：${intro.slice(0, 220)}${intro.length > 220 ? '…' : ''}` : '',
    warnings.length ? `提示：${warnings.join('；')}` : '',
  ].filter(Boolean).join('\n\n');
  openAction({
    title: `导入 TXT · ${preview.title || filename}`,
    description, submit: '导入为小说项目',
    fields: [
      {name: 'title', label: '书名', value: preview.title || '', maxlength: 200},
      {name: 'author', label: '作者', value: preview.author || '', maxlength: 120},
      {name: 'genre', label: '题材', value: '其他', maxlength: 80},
      {name: 'tone', label: '基调', value: '自然', maxlength: 200},
      {name: 'target_length', label: '篇幅', value: '长篇', maxlength: 120},
      {name: 'protagonist_goal', label: '主角核心目标（可后补）', value: '待补充', maxlength: 500},
    ],
    send: async data => {
      const result = await api('/writing/imports', {method: 'POST',
        data: {...data, filename, text}});
      notify(`导入完成：${result.title} · ${result.chapter_count} 章 · ` +
        `${Number(result.word_count || 0).toLocaleString()} 字。`);
      await loadLibrary();
      if (result.project_id) await openProject(result.project_id);
      return result;
    },
  });
}

$('new-project').onclick = () => { if (state.project) void openWorkshop(); else openWizard(); };
$('topline-back').onclick = () => { if (state.screen === 'project') void activate('overview'); };
document.querySelectorAll('[data-quick-tab]').forEach(item => {
  item.onclick = () => { if (state.screen === 'project') void activate(item.dataset.quickTab); };
});
$('open-library').onclick = openLibrary;
$('character-templates').onclick = openCharacterTemplateLibrary;
$('plot-templates').onclick = openPlotTemplateLibrary;
$('world-templates').onclick = openWorldTemplateLibrary;
$('faction-templates').onclick = openFactionTemplateLibrary;
$('refresh').onclick = () => loadLibrary();
$('open-trash').onclick = openTrash;
$('close-world-template').onclick = () => { if (!worldTemplateAnalyzing) worldTemplateDialog.close(); };
$('cancel-world-template').onclick = () => { if (!worldTemplateAnalyzing) worldTemplateDialog.close(); };
$('world-template-modes').querySelectorAll('button').forEach(button => {
  button.onclick = () => { worldTemplateMode = button.dataset.templateMode; renderWorldTemplateDialog(); };
});
$('world-template-analyze').onclick = analyzeWorldTemplateText;
$('save-world-template').onclick = saveWorldTemplate;
$('current-model-button').addEventListener('click', openModelPicker);
$('thinking-toggle').checked = Boolean(state.thinking) && modelSupportsThinking();
$('thinking-toggle').addEventListener('change', event => {
  if (event.target.disabled) return;
  state.thinking = event.target.checked;
  try { localStorage.setItem(thinkingStorageKey, state.thinking ? 'on' : 'off'); } catch { /* Storage is optional. */ }
  notify(state.thinking
    ? '已开启深度思考：模型可以输出思考过程。'
    : '已关闭深度思考：后续生成请求要求模型不输出思考过程（网关不支持时会自动忽略）。');
});

const accountDialog = $('account-dialog');
const passwordDialog = $('password-dialog');
let registering = false;
let accountBusy = false;
let passwordBusy = false;

function showAccount(message = '') {
  $('app-shell').hidden = true;
  $('account-error').textContent = message;
  $('account-error').hidden = !message;
  if (!accountDialog.open) accountDialog.showModal();
}

function resetAccount(message = '') {
  stopProgress();
  clearInterval(jobsTimer);
  jobsTimer = null;
  jobsLoading = false;
  jobList = [];
  account = null;
  setAuthToken();
  setRegistrationMode(false);
  for (const name of Object.keys(sequence)) key(name);
  for (const name of Object.keys(state)) delete state[name];
  Object.assign(state, initialState());
  session = {id: null, values: {}, question: null, custom: false, done: false, busy: false, worldTemplate: null};
  task = null;
  action.close();
  passwordDialog.close();
  $('password-form').reset();
  progressGeneration.hide();
  $('task-progress-result').replaceChildren();
  $('action-fields').replaceChildren();
  $('action-title').textContent = '';
  $('action-description').textContent = '';
  $('action-error').textContent = '';
  notify();
  $('account-name').textContent = '';
  $('account-password').value = '';
  $('activity').hidden = true;
  renderLibrary();
  render();
  showAccount(message);
}

async function enterAccount(user) {
  account = user;
  $('account-name').textContent = `${user.display_name || user.username}${user.is_admin ? ' · 管理员' : ''}`;
  $('account-password').value = '';
  accountDialog.close();
  $('app-shell').hidden = false;
  $('new-project').disabled = false;
  $('refresh').disabled = false;
  $('open-trash').disabled = false;
  $('account-logout').disabled = false;
  $('account-password-change').disabled = false;
  notify();
  clearInterval(jobsTimer);
  jobsTimer = setInterval(() => {
    if (document.hidden) return;
    // 空闲项目页/书架页不再每 4 秒拉任务列表；任务页或仍有运行中任务时才轮询。
    if (['tasks', 'progress'].includes(state.screen) || Number(state.taskMeta?.running || 0) > 0) void loadJobs();
  }, 5000);
  const route = parseAppRoute(location.pathname);
  const initialProject = route.kind === 'project' ? route.projectId : null;
  await Promise.all([
    loadLibrary(initialProject, {openTarget: route.kind === 'project', initialTab: route.tab}),
    loadJobs(), loadModels(), loadApprovals(), loadPreferences(),
  ]);
  await applyAppRoute(route, {initial: true});
  routeReady = true;
  const canonical = routePathForState();
  if (canonical) history.replaceState({}, '', canonical);
}

function setRegistrationMode(value) {
  registering = value;
  $('account-title').textContent = registering ? '注册账号' : '登录账号';
  $('account-submit').textContent = registering ? '注册并进入书架' : '登录';
  $('account-toggle').textContent = registering ? '已有账号，去登录' : '注册新账号';
  $('account-display-field').hidden = !registering;
  $('account-password').autocomplete = registering ? 'new-password' : 'current-password';
  $('account-error').hidden = true;
}

accountDialog.addEventListener('cancel', (event) => event.preventDefault());
$('account-toggle').onclick = () => setRegistrationMode(!registering);

$('account-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (accountBusy) return;
  accountBusy = true;
  const controls = [...event.currentTarget.elements];
  for (const control of controls) control.disabled = true;
  $('account-error').hidden = true;
  const data = {username: $('account-username').value.trim(), password: $('account-password').value};
  if (registering) data.display_name = $('account-display-name').value.trim();
  try {
    const receipt = await post(`/auth/${registering ? 'register' : 'login'}`, data);
    setAuthToken(receipt.access_token);
    await enterAccount(receipt.account);
  } catch (error) {
    $('account-error').textContent = error.message;
    $('account-error').hidden = false;
  } finally {
    accountBusy = false;
    for (const control of controls) control.disabled = false;
  }
});

$('account-logout').onclick = async () => {
  if (state.busy || session.busy) return;
  $('account-logout').disabled = true;
  try {
    await post('/auth/logout');
    resetAccount('已退出账号。');
  } catch (error) {
    if (error.status !== 401) notify(`退出失败：${error.message}`, 'error');
  } finally { $('account-logout').disabled = false; }
};

window.addEventListener('aitxt:unauthorized', () => resetAccount('登录已过期，请重新登录。'));

window.addEventListener('popstate', () => {
  if (!account || !routeReady) return;
  routeSuppressPush = true;
  void (async () => {
    try { await applyAppRoute(parseAppRoute(location.pathname)); }
    finally { routeSuppressPush = false; }
  })();
});

$('account-password-change').onclick = () => {
  if (!account || state.busy || session.busy || passwordBusy) return;
  $('password-error').hidden = true;
  $('password-form').reset();
  passwordDialog.showModal();
};
$('cancel-password').onclick = () => { if (!passwordBusy) passwordDialog.close(); };
passwordDialog.addEventListener('cancel', (event) => { if (passwordBusy) event.preventDefault(); });
passwordDialog.addEventListener('close', () => $('password-form').reset());
$('password-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (passwordBusy) return;
  const data = {current_password: $('current-password').value, new_password: $('new-password').value};
  if (data.new_password !== $('confirm-password').value) {
    $('password-error').textContent = '两次输入的新密码不一致。';
    $('password-error').hidden = false;
    return;
  }
  const requestingAccount = account;
  const controls = [...event.currentTarget.elements];
  passwordBusy = true;
  for (const control of controls) control.disabled = true;
  $('password-error').hidden = true;
  try {
    await post('/auth/password', data);
    if (account === requestingAccount) resetAccount('密码已修改，请使用新密码重新登录。');
  } catch (error) {
    if (account === requestingAccount) {
      $('password-error').textContent = error.message;
      $('password-error').hidden = false;
    }
  } finally {
    passwordBusy = false;
    for (const control of controls) control.disabled = false;
  }
});

async function initializeAccount() {
  showAccount();
  if (!getAuthToken()) return;
  try { await enterAccount(await api('/auth/me')); }
  catch (error) { showAccount(error.status === 401 ? '请重新登录。' : error.message); }
}

export const ready = initializeAccount();
