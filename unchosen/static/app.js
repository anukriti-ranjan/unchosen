'use strict'

const byId = id => document.getElementById(id)
const main = byId('main')
const drawer = byId('drawer')
const editor = byId('editor')
const projectEditor = byId('project-editor')
const destination = byId('issue-project')
const apiRoot = document.body.dataset.apiOrigin + '/v1/'
let workspace
const picker = byId('workspace-picker')
const workspaceEditor = byId('workspace-editor')
const memberEditor = byId('member-editor')
let project
let projects = []
const statuses = ['Backlog', 'Ready', 'In progress', 'Blocked', 'In review', 'Done', 'Cancelled']
const issueEditor = byId('issue-editor')
const dependencyEditor = byId('dependency-editor')
let filter = ''
let boardStatus = ''
let agentFilter = ''
let agents = []
let issueSection = 'graph'
let issues = []
let current
let loading
let queued = false
let retry
let routeVersion = 0

function esc(value) {
  return String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

async function api(path, data, signal, method = 'POST') {
  const options = data ? {
    method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  } : {signal}
  const response = await fetch(apiRoot + path, options)
  const result = await response.json()
  if (!response.ok) throw Error(result.error)
  return result
}

function badge(status) {
  const color = {'In progress':'active', Blocked:'pending', 'In review':'pending', Done:'done', Approved:'done', Pending:'pending',
    Unreviewed:'pending', Running:'active', Waiting:'pending', Completed:'done', 'Changes requested':'pending'}[status] || ''
  return `<span class="badge ${color}">${esc(status)}</span>`
}

function stamp(record) {
  return esc(record.actor) + ' · ' + timestamp(record.created)
}

function timestamp(value) {
  const date = new Date(value)
  return `<time title="${esc(date.toLocaleString())}">${date.toLocaleString(undefined,
    {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'})}</time>`
}

function projectLink(id, view) {
  return '#workspace/' + workspace.id + '/project/' + id + '/' + view
}

function issuePath() {
  return 'workspaces/' + workspace.id + '/projects/' + project.id + '/issues'
}

function renderProjects(view) {
  const selected = editor.open ? destination.value : String(project.id)
  destination.innerHTML = projects.map(item =>
    `<option value="${item.id}">${esc(item.name)} · ${esc(item.code)}</option>`).join('')
  destination.value = selected
  byId('projects').innerHTML = projects.map(item => `
    <a href="${projectLink(item.id, view === 'issue' ? 'board' : view)}"
      ${item.id === project.id ? 'aria-current="page"' : ''}>
      <strong>${esc(item.name)}</strong><small>${esc(item.code)}</small>
    </a>`).join('')
  for (const name of ['board', 'issues', 'reviews', 'agents']) {
    byId(name).href = projectLink(project.id, name)
    byId(name).classList.toggle('active', view === name)
  }
  byId('home').href = projectLink(project.id, 'board')
  byId('new').disabled = workspace.role === 'viewer'
}

function newIssue() {
  destination.value = String(project.id)
  setIssueDestination()
  byId('message').textContent = ''
  editor.showModal()
}

function setIssueDestination() {
  const target = projects.find(item => item.id === Number(destination.value))
  byId('form').querySelector('.primary').textContent = 'Create issue in ' + target.code
}

destination.onchange = setIssueDestination

function owner(issue) {
  return issue.agent || (issue.status === 'Done' && issue.last_agent) || issue.assignee || issue.last_agent
}

function card(issue, list) {
  const link = projectLink(project.id, 'issue/' + issue.id)
  const option = issue.discarded || issue.considered
  const choice = issue.decision_id ? `<a class="choice-link" href="${link}/decision/${issue.decision_id}">
    <small>Selected</small> <b>${esc(issue.selected)}</b>
    ${option ? `<span><small>${issue.discarded ? 'Discarded' : 'Considered'}</small> <b>${esc(option)}</b></span>` : ''}
  </a>` : ''
  return `<div class="card ${list ? 'line' : ''}">
    <small>${esc(issue.key)}${issue.priority === 'Normal' ? '' : ' · ' + esc(issue.priority)}</small>
    <a href="${link}" class="issue-link"><strong>${esc(issue.title)}</strong></a>
    ${list ? badge(issue.status) : ''}
    ${list ? '' : choice}
    <span class="owner">${owner(issue) ? `<b>${esc(owner(issue))}</b> · ${issue.agent ? 'Running' : issue.assignee && issue.status !== 'Done' ? 'Assigned' : 'Last run'}` : 'Unassigned'}</span>
    <small>${issue.decisions} decision${issue.decisions === 1 ? '' : 's'}</small>
    ${issue.pending ? badge(issue.pending + ' to review') : ''}
  </div>`
}

function renderAgents() {
  main.innerHTML = `<div class="row heading"><h1>Agent activity</h1><small>${esc(project.name)}</small></div>
    ${agents.map(({actor},index) => {
      const work = issues.filter(issue => owner(issue) === actor)
      const running = work.filter(issue => issue.agent)
      const waiting = work.filter(issue => issue.assignee && ['Ready','Backlog','Blocked'].includes(issue.status))
      const latest = work.slice().sort((a,b) => (b.last_started || '').localeCompare(a.last_started || ''))[0]
      const active = running.length ? running : waiting.length ? waiting : latest ? [latest] : []
      return `<article class="agent-row"><div class="row"><h2>${esc(actor)}</h2>
        ${badge(running.length ? 'Running' : waiting.length ? 'Waiting' : latest && latest.status === 'Done' ? 'Completed' : 'Idle')}</div>
        ${active.map(issue => `<a href="${projectLink(project.id,'issue/'+issue.id)}">${esc(issue.key)} · ${esc(issue.title)}</a>`).join('')}
        ${work.length ? '<button data-agent="'+index+'">View on board ('+work.length+')</button>' : ''}</article>`
    }).join('') || '<p>No agents in this project yet.</p>'}`
}

function renderList(view) {
  if (view === 'agents') return renderAgents()
  if (!agents.some(a => a.actor === agentFilter)) agentFilter = ''
  const matching = issues.filter(issue => (!agentFilter || owner(issue) === agentFilter) &&
    [issue.key, issue.title, owner(issue),
    issue.selected, issue.discarded, issue.considered, issue.decision_title].join(' ')
    .toLowerCase().includes(filter.toLowerCase()))
  const title = {board:'Board', issues:'Issues', reviews:'Reviews due'}[view]
  const results = byId('results')
  if (!results) {
    main.innerHTML = `<div class="row heading"><div><small class="project-name">${esc(project.name)}</small><h1>${title}</h1></div>
      <div class="row"><select id="agent-filter" aria-label="Filter by agent"></select>
      <input id="filter" type="search" placeholder="Filter issues and choices" aria-label="Filter issues and choices"></div></div>
      <div id="results"></div>`
    byId('filter').value = filter
    byId('filter').oninput = event => { filter = event.target.value; renderList(view) }
  }
  const select = byId('agent-filter')
  const names = agents.map(a => a.actor)
  const choices = '<option value="">All agents</option>' + names.map((name,i) => `<option value="${i}">${esc(name)}</option>`).join('')
  if (select.dataset.choices !== choices) {
    select.innerHTML = choices
    select.dataset.choices = choices
    select.value = agentFilter ? String(names.indexOf(agentFilter)) : ''
    select.onchange = () => {
      agentFilter = names[select.value] || ''
      if (view === 'board') history.replaceState(null, '', projectLink(project.id,
        agentFilter ? 'board/agent/' + encodeURIComponent(agentFilter) : 'board'))
      renderList(view)
    }
  }
  const output = byId('results')
  if (view === 'board') {
    const groups = statuses.map(status => ({status, items:matching.filter(issue => issue.status === status)}))
    const shown = groups.filter(group => boardStatus ? group.status === boardStatus : group.items.length || group.status === 'Ready')
    output.innerHTML = `<div class="status-strip" aria-label="Filter board by status">
      ${[{status:'', items:matching}, ...groups].map(group => `<button data-status="${group.status}"
        aria-pressed="${group.status === boardStatus}">${group.status || 'All'} <small>${group.items.length}</small></button>`).join('')}
      </div><div class="board">${shown.map(({status, items}) => {
      return `<section class="column"><h2>${badge(status)} <small>${items.length}</small></h2>
        ${items.map(item => card(item, false)).join('')}
        ${!items.length && status !== 'Ready' ? '<p class="empty-column">No matching issues</p>' : ''}
        ${status === 'Ready' && workspace.role !== 'viewer' ? '<button id="add">＋ Add issue</button>' : ''}</section>`
    }).join('')}</div>`
    if (byId('add')) byId('add').onclick = newIssue
  } else {
    const items = view === 'reviews' ? matching.filter(item => item.pending) : matching
    const explanation = view === 'reviews' ? '<p class="description">This queue counts required reviews and requested changes. Optional reviews appear on the issue.</p>' : ''
    output.innerHTML = explanation + (items.map(item => card(item, true)).join('') ||
      (view === 'reviews' ? '<p>No reviews due.</p>' : '<p>No matching issues.</p>'))
  }
}

function optionTiming(option) {
  if (option.retrospective === true) return 'Retrospective'
  if (option.retrospective === false) return 'Agent reports considering it at the time'
  return 'Timing unknown'
}

function options(record, superseded = false) {
  return `<div class="options">${record.alternatives.map(option => {
    const selected = option.disposition === 'selected'
    const label = selected && superseded ? 'Superseded' : option.disposition
    return `<div class="option ${selected && !superseded ? 'chosen' : ''}">
      <small>${label}</small>
      <strong>${esc(option.label)}</strong>
      ${selected ? '' : '<small>' + optionTiming(option) + '</small>'}
      ${option.description ? '<p>' + esc(option.description) + '</p>' : ''}
      ${option.trade_offs ? '<p><b>Trade-offs</b> ' + esc(option.trade_offs) + '</p>' : ''}
      ${option.reason ? '<p>' + esc(option.reason) + '</p>' : ''}
    </div>`
  }).join('')}</div>`
}

function reviewState(decision) {
  const review = current.records.filter(r => r.decision === decision.id && r.kind === 'review').pop()
  return review ? review.verdict : decision.review_required ? 'Pending' : 'Unreviewed'
}

function evidence(record) {
  const linked = current.records.find(r => r.id === record.decision)
  const option = linked && linked.alternatives.find(a => a.id === record.alternative_id)
  const result = Object.entries(record.test_results || {}).map(([k,v]) => v + ' ' + k).join(' · ')
  return `<section id="evidence-${record.id}" tabindex="-1" class="note"><small>${stamp(record)}
    ${record.decision ? ' · Decision #' + record.decision : ''}${option ? ' · ' + esc(option.label) : ''}</small>
    ${result ? '<p class="test-counts">' + result + '</p>' : ''}
    ${record.commit ? '<p>Commit ' + esc(record.commit) + '</p>' : ''}
    ${record.artifact ? '<p>Artifact ' + esc(record.artifact) + '</p>' : ''}
    <p>${esc(record.summary)}</p>
    ${record.uri ? '<a target="_blank" rel="noopener noreferrer" href="' + esc(record.uri).replace(/"/g, '&quot;') + '">Open evidence</a>' : ''}
  </section>`
}

let executionMode = false
let inspected = null
let zoom = 100
let showHistory = false
let showDiscarded = true
const compareEditor = byId('compare-editor')

function evidenceLinks(id) {
  const notes = current.records.filter(r => r.kind === 'add_evidence' && r.decision === id)
  return notes.map(r => `<button data-evidence="${r.id}">Evidence #${r.id}</button>`).join('')
}

function graphBranch(record, nodes) {
  const node = nodes.get(String(record.id))
  const plan = node.kind === 'plan'
  const choices = record.alternatives.filter(a => showDiscarded || a.disposition !== 'discarded')
  const ordered = choices.slice().sort((a,b) => Number(b.disposition === 'selected') - Number(a.disposition === 'selected'))
  const single = record.alternatives.length === 1
  const run = current.runs.findIndex(r => r.id === record.run) + 1
  const previous = record.previous || record.supersedes
  const title = plan && single ? record.selected : node.label
  return `<article class="branch">
    <div class="row"><small>${plan ? 'Plan ' + record.revision : 'Decision #' + record.id}
      ${node.state === 'superseded' ? ' · Superseded' : ''}</small>${node.review_state ? badge(node.review_state) : ''}</div>
    <button class="graph-node question" data-record="${record.id}">${esc(title)}</button>
    ${plan && single ? '' : `<div class="branch-options ${ordered.length === 1 ? 'single' : ''}">
      ${ordered.map(option => `<div class="path ${option.disposition}">
        <button class="graph-node" data-record="${record.id}" data-option="${record.alternatives.indexOf(option)}">
          <small>${option.disposition === 'selected' ? '✓ ' : option.disposition === 'discarded' ? '× ' : ''}${option.disposition}</small>
          <strong>${esc(option.label)}</strong>
          ${option.disposition === 'selected' ? '' : '<span>' + optionTiming(option) + '</span>'}
          ${[option.description, option.trade_offs, option.reason].filter(Boolean).map(v => '<span>'+esc(v)+'</span>').join('')}
          ${Object.entries(option.dimensions || {}).map(([k,v]) => '<span>'+esc(k)+' · '+esc(v)+'</span>').join('')}
        </button></div>`).join('')}</div>`}
    ${single ? '<small class="missing">No other alternatives reported</small>' : ''}
    <p class="why">${esc(record.rationale)}</p>
    <div class="row branch-footer"><small>${stamp(record)} · Run ${run}</small>
      <div>${previous ? '<button data-record="'+previous+'">Supersedes #'+previous+'</button>' : ''}
        ${evidenceLinks(record.id)}
        ${!single ? '<button data-compare="'+record.id+'">Compare</button>' : ''}</div></div>
  </article>`
}

function inspector(record, index) {
  if (!record) return '<h2>Decision details</h2><p>Select a plan or decision to inspect it.</p>'
  const option = record.alternatives[index]
  const decision = record.kind === 'record_decision'
  const run = current.runs.findIndex(r => r.id === record.run) + 1
  return `<h2>${decision ? 'Decision details' : 'Plan details'}</h2>
    <small>${decision ? 'Decision #' + record.id : 'Plan ' + record.revision}</small>
    <h3>${esc(record.title || record.selected)}</h3>
    ${option && (decision || record.alternatives.length > 1) ? `${badge(option.disposition)} <h3>${esc(option.label)}</h3>
      ${option.disposition === 'selected' ? '' : '<small>' + optionTiming(option) + '</small>'}
      ${[option.description,option.trade_offs,option.reason].filter(Boolean).map(v => '<p>'+esc(v)+'</p>').join('')}
      ${Object.entries(option.dimensions || {}).map(([key,value]) => '<p>'+esc(key)+' · '+esc(value)+'</p>').join('')}` : ''}
    <h3>Rationale</h3><p>${esc(record.rationale)}</p>
    ${record.context ? '<h3>Context</h3><p>'+esc(record.context)+'</p>' : ''}
    <p><small>${stamp(record)} · Run ${run}</small></p>
    ${decision ? badge(reviewState(record)) : ''}
    <div class="inspector-actions">
      ${decision ? '<button class="primary" data-decision="'+record.id+'">'+
        (['Done','Cancelled'].includes(current.status) || !['owner','admin','reviewer'].includes(workspace.role)
          ? 'View review history' : 'Review decision')+'</button>' : ''}
      ${record.alternatives.length > 1 ? '<button data-compare="'+record.id+'">Compare</button>' : ''}
      ${evidenceLinks(record.id)}
    </div>`
}

function executionGraph(nodes, visible) {
  const records = current.records.filter(r => r.alternatives && visible(r))
  return current.runs.map((run, index) => {
    const steps = records.filter(r => r.run === run.id)
    const label = run.end_reason || (run.ended ? 'Ended' : 'Active')
    return `<section class="execution-run">
      <div class="row"><h2>Run ${index+1} · ${esc(run.agent)}</h2>
        <small>${timestamp(run.started)} · ${esc(label)}</small></div>
      ${steps.map(record => {
        const node = nodes.get(String(record.id))
        const sources = current.graph.edges.filter(e => e.target === node.id)
        const links = sources.map(edge => {
          const source = nodes.get(edge.source)
          return `<button data-record="${source.record}">${edge.kind === 'superseded_by' ? 'Supersedes ' : 'From '}
            ${source.kind === 'plan' ? esc(source.label) : 'decision #' + source.record}</button>`
        }).join('')
        return `<div class="execution-step">
          <div class="step-source">${links}</div>
          <div class="step-choices">
            <button class="step-title" data-record="${record.id}">${esc(node.label)}
              ${node.state === 'superseded' ? ' · Superseded' : ''}</button>
            <div class="step-options">${record.alternatives.map((option,i) =>
              !showDiscarded && option.disposition === 'discarded' ? '' :
              `<button class="step-option ${option.disposition}" data-record="${record.id}" data-option="${i}">
                <small>${option.disposition}</small><strong>${esc(option.label)}</strong>
                ${option.disposition === 'selected' ? '' : '<small>' + optionTiming(option) + '</small>'}</button>`).join('')}</div>
          </div></div>`
      }).join('') || '<p>No visible choices in this run.</p>'}
    </section>`
  }).join('')
}

function renderGraph(plans, decisions) {
  const nodes = new Map(current.graph.nodes.map(node => [node.id, node]))
  const visible = record => showHistory || nodes.get(String(record.id)).state !== 'superseded'
  const discarded = current.graph.nodes.filter(n => n.state === 'discarded').length
  const superseded = current.graph.nodes.filter(n => n.state === 'superseded').length
  const lanes = executionMode ? executionGraph(nodes, visible) : plans.map(plan => {
    const related = decisions.filter(d => d.plan === plan.id && visible(d))
    if (!visible(plan) && !related.length) return ''
    return `<section class="lane">
      ${related.map(d => graphBranch(d, nodes)).join('')}
      ${visible(plan) ? graphBranch(plan, nodes) : '<small>From superseded plan '+plan.revision+'</small>'}
    </section>`
  }).join('')
  const initial = decisions.find(visible) || plans.find(visible)
  const prior = inspected && current.records.find(r => r.id === inspected.id)
  if (prior && (!visible(prior) || (!showDiscarded && prior.alternatives[inspected.index] &&
      prior.alternatives[inspected.index].disposition === 'discarded'))) inspected = null
  if (!inspected && initial) {
    inspected = {id:initial.id, index:initial.alternatives.findIndex(a => a.disposition === 'selected')}
  }
  const selected = inspected && current.records.find(r => r.id === inspected.id)
  return `<div class="graph-controls">
    <button id="history-toggle" aria-pressed="${showHistory}">Show superseded (${superseded})</button>
    <button id="discard-toggle" aria-pressed="${showDiscarded}">Show discarded (${discarded})</button>
    <button id="zoom-out" aria-label="Zoom out">−</button><small>${zoom}%</small>
    <button id="zoom-in" aria-label="Zoom in">+</button>
  </div>
  <div class="graph-layout">
    <div class="graph-viewport" aria-label="Plan and decision graph">
      <div class="graph zoom-${zoom}">${lanes || '<p>Waiting for a plan.</p>'}</div>
    </div>
    <aside id="inspector" aria-live="polite">${inspector(selected, inspected && inspected.index)}</aside>
  </div>`
}

function inspectRecord(id, index) {
  const record = current.records.find(r => r.id === id)
  inspected = {id, index}
  const panel = byId('inspector')
  panel.innerHTML = inspector(record, index)
  highlightSelection()
  if (window.matchMedia('(max-width: 900px)').matches) panel.scrollIntoView({block:'start'})
}

function highlightSelection() {
  if (!inspected) return
  for (const button of main.querySelectorAll('[data-record]')) {
    const selected = Number(button.dataset.record) === inspected.id &&
      (Number(button.dataset.option) === inspected.index || (!button.dataset.option && Number.isNaN(inspected.index)))
    if (selected) button.setAttribute('aria-current', 'true')
    else button.removeAttribute('aria-current')
  }
}

function compare(id) {
  const record = current.records.find(r => r.id === id)
  const choices = record.alternatives
  const selected = choices.findIndex(option => option.disposition === 'selected')
  const optionsHtml = choices.map((option, index) => `<option value="${index}">${esc(option.label)}</option>`).join('')
  compareEditor.querySelector('h2').textContent = 'Compare alternatives'
  byId('compare-options').innerHTML = `<small>${esc(record.title || 'Plan ' + record.revision)} · ${esc(current.key)}</small>
    <div class="comparison">${[0, 1].map(i => `<label>Option ${i+1}<select id="choice-${i}">${optionsHtml}</select></label>`).join('')}</div>
    <div id="comparison-rows"></div>
    <h3>Why this option was selected</h3><p>${esc(record.rationale)}</p>
    ${evidenceLinks(id)}`
  const selects = [byId('choice-0'), byId('choice-1')]
  selects[0].value = selected
  selects[1].value = selected === 0 ? 1 : 0
  function draw() {
    const pair = selects.map(select => choices[Number(select.value)])
    const dimensions = new Set(pair.reduce((keys,a) => keys.concat(Object.keys(a.dimensions || {})), []))
    const rows = [['Timing', ...pair.map(optionTiming)]]
    for (const name of dimensions) rows.push([name, ...pair.map(a => a.dimensions && a.dimensions[name])])
    for (const [name, field] of [['Description','description'], ['Trade-offs','trade_offs'], ['Reason','reason']]) {
      if (pair.some(a => a[field])) rows.push([name, ...pair.map(a => a[field])])
    }
    const tests = pair.map(a => current.records.filter(r => r.decision === id && r.alternative_id === a.id && r.test_results)
      .map(r => Object.entries(r.test_results).map(([k,v]) => v + ' ' + k).join(' · ')).join(' / '))
    if (tests.some(Boolean)) rows.push(['Test results', ...tests])
    byId('comparison-rows').innerHTML = `<table><thead><tr><th>Option</th>${pair.map(a =>
      `<th>${badge(a.disposition)}<strong>${esc(a.label)}</strong></th>`).join('')}</tr></thead>
      <tbody>${rows.map(([name,...values]) => `<tr><th scope="row">${esc(name)}</th>
        ${values.map(v => '<td>'+(v ? esc(v) : '<small>Not reported</small>')+'</td>').join('')}</tr>`).join('')}</tbody></table>`
  }
  for (const select of selects) select.onchange = draw
  draw()
  drawer.close()
  if (!compareEditor.open) compareEditor.show()
}

byId('close-compare').onclick = () => compareEditor.close()

function renderIssue() {
  const item = current
  const plans = item.records.filter(r => r.kind === 'record_plan').reverse()
  const decisions = item.records.filter(r => r.kind === 'record_decision')
  const notes = item.records.filter(r => r.kind === 'add_evidence')
  const run = item.runs[item.runs.length - 1]
  const pending = decisions.filter(d => ['Pending', 'Changes requested'].includes(reviewState(d))).length
  const unreviewed = decisions.filter(d => reviewState(d) === 'Unreviewed').length
  const alternatives = decisions.reduce((count,d) => count + d.alternatives.length, 0)
  const discarded = item.graph.nodes.filter(n => n.state === 'discarded' && decisions.some(d => d.id === n.record)).length
  const tests = notes.slice().reverse().find(r => r.test_results)
  const evidenceOpen = byId('evidence') && byId('evidence').open
  const review = (pending ? badge(pending + (pending === 1 ? ' review due' : ' reviews due')) : '') +
    (unreviewed ? badge(unreviewed + ' unreviewed · optional') : '') +
    (decisions.length && !pending && !unreviewed ? badge('Reviewed') : '')
  const disclosure = item.decision_disclosure === 'none reported' ? 'No material decisions reported' :
    item.decision_disclosure === 'not reported' ? 'Decision disclosure missing' : ''
  main.innerHTML = `<div class="row"><a href="${projectLink(project.id, 'board')}">${esc(workspace.name)} / ${esc(project.name)} / ${esc(item.key)}</a>
    <details class="overflow"><summary aria-label="Issue actions">•••</summary><div>
      ${workspace.role === 'viewer' ? '' : '<button id="edit-issue">Edit issue</button>'}
      <button data-export="json">Export JSON</button><button data-export="markdown">Export Markdown</button>
    </div></details></div>
    <h1>${esc(item.title)}</h1>
    <div class="issue-meta">${badge(item.status)} ${review}
      <small>${run ? (run.ended ? 'Last run by ' : 'Working now · ') + esc(run.agent) : esc(item.assignee || 'Unassigned')}</small></div>
    <p class="outcome">${esc(item.outcome || item.description)}</p>
    ${disclosure ? '<p class="disclosure">'+disclosure+'</p>' : ''}
    <div class="metrics">
      <div><strong>${decisions.length}</strong>Decisions</div>
      <div><strong>${alternatives}</strong>Options</div>
      <div><strong>${discarded}</strong>Discarded</div>
      ${tests ? `<button data-evidence="${tests.id}"><strong>${Object.entries(tests.test_results).map(([k,v]) => v + ' ' + k).join(' · ')}</strong>Latest test results · Evidence #${tests.id}</button>` : ''}
    </div>
    <nav class="issue-tabs" aria-label="Issue sections">
      ${Object.entries({graph:'Decision graph',overview:'Overview',runs:'Runs',activity:'Activity'}).map(([key,label]) =>
        `<button data-section="${key}" aria-pressed="${issueSection === key}">${label}</button>`).join('')}
      <button data-evidence="0">Evidence (${notes.length})</button>
    </nav>
    ${issueSection === 'graph' ? `<div class="graph-mode">
      <button id="toggle-graph" aria-pressed="${!executionMode}">Decision list</button>
      <button id="execution" aria-pressed="${executionMode}">Execution graph</button></div>
      ${renderGraph(plans, decisions)}` : ''}
    ${issueSection === 'overview' ? `<section class="issue-panel">
      <h2>Description</h2><p>${esc(item.description)}</p>
      <small>${esc(item.priority)} priority · ${esc(item.assignee || 'Unassigned')}</small>
      ${item.acceptance_criteria ? '<h2>Acceptance criteria</h2><p>' + esc(item.acceptance_criteria) + '</p>' : ''}
      ${item.follow_up ? '<h2>Follow-up</h2><p>' + esc(item.follow_up) + '</p>' : ''}
      <h2>Dependencies</h2>
      ${item.blocked_reason ? '<p>' + esc(item.blocked_reason) + '</p>' : ''}
      ${item.blockers.map(b => `<section class="note"><a href="${projectLink(project.id, 'issue/' + b.id)}">${esc(b.key)}</a>
        ${badge(b.status)} ${workspace.role === 'viewer' ? '' : '<button data-remove="' + b.id + '">Remove</button>'}</section>`).join('') || '<p>No dependencies</p>'}
      ${workspace.role === 'viewer' || ['Done','Cancelled'].includes(item.status) ? '' : '<button id="add-blocker">Add blocker</button>'}
    </section>` : ''}
    ${issueSection === 'runs' ? item.runs.map((r, i) => `<section class="note"><strong>${esc(r.agent)}</strong>
      <small>Run ${i+1} · ${r.end_reason === 'expired' ? 'Lease expired' : r.ended ? 'Ended' : 'Active'}</small>
      ${!r.ended && r.lease_expires_at ? '<small>Lease expires ' + timestamp(r.lease_expires_at) + '</small>' : ''}
      <small>${timestamp(r.started)}</small></section>`).reverse().join('') || '<p>No runs yet</p>' : ''}
    ${issueSection === 'activity' ? item.records.slice().reverse().map(r => `<section class="note">
      <small>${stamp(r)}</small><strong>${esc(r.kind.replace(/_/g, ' '))} · #${r.id}</strong>
      <p>${esc(r.title || r.status || r.verdict || r.selected || r.follow_up || '')} ${esc(r.reason || '')}</p></section>`).join('') || '<p>No activity yet</p>' : ''}
    <details id="evidence" ${evidenceOpen ? 'open' : ''}><summary>Evidence (${notes.length})</summary>
      ${notes.map(evidence).join('') || '<p>No evidence reported</p>'}</details>`
  highlightSelection()
}

function revealEvidence(id) {
  drawer.close()
  compareEditor.close()
  const panel = byId('evidence')
  panel.open = true
  const target = byId('evidence-' + id) || panel.querySelector('summary')
  target.focus()
  target.scrollIntoView({block:'center'})
}

async function openDecision(id) {
  const version = routeVersion
  const target = issuePath() + '/' + current.id + '/decisions/' + id
  const d = await api(target)
  if (version !== routeVersion) return
  drawer.dataset.decision = id
  const run = current.runs.findIndex(r => r.id === d.run) + 1
  drawer.innerHTML = `<div class="row"><small>${esc(d.issue_key)} / Decision #${d.id}</small>
    <button id="close" aria-label="Close decision">×</button></div>
    <h2>${esc(d.title)}</h2>
    <div class="row"><span id="review-state"></span><small>${stamp(d)}</small></div>
    <h3>Rationale</h3><p>${esc(d.rationale)}</p>
    <h3>Alternatives</h3>${options(d)}
    ${d.alternatives.length > 1 ? '<button data-compare="' + d.id + '">Compare alternatives</button>' : ''}
    ${d.alternatives.length === 1 ? '<small>No other alternatives reported</small>' : ''}
    ${d.context ? '<h3>Context</h3><p>' + esc(d.context) + '</p>' : ''}
    <details><summary>Decision details</summary>
    <dl><dt>Source</dt><dd>Agent reported · Run ${run}</dd>
    <dt>Origin</dt><dd>${esc((d.origin || 'Not reported').replace(/_/g, ' '))}</dd>
    <dt>Impact</dt><dd>${esc(d.impact || 'Not reported')}</dd>
    <dt>Plan</dt><dd>Revision ${current.records.find(r => r.id === d.plan).revision}</dd>
    <dt>Review</dt><dd>${d.review_required ? 'Required' : 'Optional'}</dd>
    ${d.supersedes ? '<dt>Supersedes</dt><dd>Decision #' + d.supersedes + '</dd>' : ''}</dl></details>
    <h3>Evidence</h3><div id="decision-evidence"></div>
    <h3>Review history</h3><div id="review-history"></div>
    <form id="review">
      <label>Review outcome<select name="verdict"><option>Approved</option>
        <option>Changes requested</option><option>Waived</option></select></label>
      <label>Reason<textarea name="reason" required maxlength="2000"></textarea></label>
      <p id="feedback" role="alert"></p><button class="primary">Save review</button>
    </form>`
  byId('close').onclick = () => drawer.close()
  drawer.onclose = () => {
    if (version === routeVersion && location.hash.endsWith('/decision/' + id)) {
      history.replaceState(null, '', projectLink(project.id, 'issue/' + current.id))
    }
  }
  const form = byId('review')
  form.onsubmit = event => submit(event, target + '/review', 'feedback', {
    previous: Number(form.dataset.previous) || null
  }, () => {
    form.reset()
    byId('feedback').textContent = ''
    refresh()
  })
  updateDecision(d.reviews)
  compareEditor.close()
  if (!drawer.open) drawer.show()
  refresh()
}

function updateDecision(reviews) {
  const id = Number(drawer.dataset.decision)
  const decision = current.records.find(r => r.id === id)
  const related = current.records.filter(r => r.decision === id)
  reviews = reviews || related.filter(r => r.kind === 'review')
  const last = reviews[reviews.length - 1]
  byId('review-state').innerHTML = badge(last ? last.verdict : reviewState(decision))
  byId('decision-evidence').innerHTML = evidenceLinks(id) || '<small>None linked</small>'
  byId('review-history').innerHTML = reviews.map(r => `<section class="note">${badge(r.verdict)}
    <p>${esc(r.reason)}</p><small>${stamp(r)}</small></section>`).join('') || '<small>No reviews yet</small>'
  const form = byId('review')
  const previous = last ? String(last.id) : ''
  if (form.dataset.previous !== undefined && form.dataset.previous !== previous && form.elements.reason.value) {
    byId('feedback').textContent = 'A new review arrived. Check the history before saving your review.'
  }
  form.dataset.previous = previous
  form.hidden = ['Done', 'Cancelled'].includes(current.status) || !['owner', 'admin', 'reviewer'].includes(workspace.role)
}

async function submit(event, path, message, data, onSuccess, method = 'POST') {
  event.preventDefault()
  const version = routeVersion
  const button = event.target.querySelector('.primary')
  if (button.disabled) return
  button.disabled = true
  try {
    for (const [key, value] of new FormData(event.target)) data[key] = value
    const result = await api(path, data, undefined, method)
    if (version === routeVersion) onSuccess(result)
  } catch (error) {
    if (version === routeVersion) byId(message).textContent = error.message
  } finally {
    button.disabled = false
  }
}

function same(a, b) {
  return JSON.stringify(a) === JSON.stringify(b)
}

async function loadIssues(get, path) {
  const items = []
  let page = await get(path)
  while (page.length) {
    items.push(...page)
    if (page.length < 100) break
    page = await get(path + '?before=' + page[page.length - 1].id)
  }
  return items
}

async function refresh() {
  if (loading) {
    queued = true
    return
  }
  const controller = new AbortController()
  loading = controller
  const timeout = setTimeout(() => controller.abort(), 10000)
  const get = path => api(path, null, controller.signal)
  const parts = location.hash.slice(1).split('/')
  const workspaceId = parts[0] === 'workspace' ? Number(parts.splice(0, 2)[1]) : null
  const scoped = parts[0] === 'project'
  const [view, id] = scoped ? parts.slice(2) : parts
  const issueView = view === 'issue' && /^\d+$/.test(id)
  try {
    const spaces = await get('workspaces')
    if (loading !== controller) return
    const selectedSpace = spaces.find(row => row.id === workspaceId) || spaces[0]
    if (!selectedSpace) {
      main.textContent = 'You have no workspace access.'
      byId('projects').innerHTML = ''
      picker.innerHTML = ''
      byId('new-project').hidden = true
      byId('members').hidden = true
      memberEditor.close()
      byId('new').disabled = true
      drawer.close()
      editor.close()
      projectEditor.close()
      return
    }
    if (workspaceId && workspaceId !== selectedSpace.id) {
      location.replace('#workspace/' + selectedSpace.id)
      return
    }
    const prefix = 'workspaces/' + selectedSpace.id + '/'
    const available = await get(prefix + 'projects')
    if (loading !== controller) return
    if (!scoped || !available.some(row => row.id === Number(parts[1]))) {
      if (available.length) {
        const oldIssue = !scoped && issueView ? await get(prefix + 'issues/' + id) : null
        if (loading !== controller) return
        const projectId = oldIssue ? oldIssue.project_id : available[0].id
        const page = oldIssue ? 'issue/' + id : ['issues', 'reviews', 'agents'].includes(view) ? view : 'board'
        location.replace('#workspace/' + selectedSpace.id + '/project/' + projectId + '/' + page)
        return
      }
    }
    const spaceChanged = !same(workspace, selectedSpace)
    workspace = selectedSpace
    const options = spaces.map(space => '<option value="' + space.id + '">' + esc(space.name) + '</option>').join('')
    if (picker.dataset.options !== options) {
      picker.innerHTML = options + '<option value="new">＋ New workspace</option>'
      picker.dataset.options = options
    }
    picker.value = String(workspace.id)
    byId('new-project').hidden = !['owner', 'admin'].includes(workspace.role)
    byId('members').hidden = byId('new-project').hidden
    if (byId('members').hidden) memberEditor.close()
    if (!available.length) {
      projects = []
      project = null
      byId('projects').innerHTML = ''
      byId('new').disabled = true
      byId('count').textContent = '0'
      drawer.close()
      editor.close()
      main.textContent = byId('new-project').hidden ? 'No projects assigned.' : 'Create a project to get started.'
      return
    }
    const selected = available.find(row => row.id === Number(parts[1]))
    const path = prefix + 'projects/' + selected.id + '/issues'
    const [list, item, directory] = await Promise.all([loadIssues(get, path), issueView ? get(path + '/' + id) : null,
      issueView ? null : get(prefix + 'projects/' + selected.id + '/agents')])
    if (loading !== controller) return
    if (spaceChanged || !project || !same(available, projects)) {
      projects = available
      project = selected
      renderProjects(view)
      if (spaceChanged) issues = null
    }
    if (!same(list, issues) || !same(directory, agents)) {
      issues = list
      agents = directory
      if (view === 'board' && id === 'agent' && parts[4] && !byId('results')) {
        agentFilter = (agents.find(a => encodeURIComponent(a.actor) === parts[4]) || {}).actor || ''
      }
      byId('count').textContent = issues.reduce((total, issue) => total + issue.pending, 0)
      if (!item) renderList(['issues', 'reviews', 'agents'].includes(view) ? view : 'board')
    }
    if (item && (spaceChanged || !same(item, current))) {
      const initial = !current
      current = item
      renderIssue()
      if (drawer.open) updateDecision()
      if (initial && parts[4] === 'decision' && /^\d+$/.test(parts[5])) {
        await openDecision(Number(parts[5]))
      }
    }
    clearTimeout(retry)
    byId('error').hidden = true
    byId('sync').hidden = true
  } catch (error) {
    if (loading !== controller) return
    if (project && (error.name === 'AbortError' || error instanceof TypeError)) {
      byId('sync').textContent = 'Reconnecting…'
      byId('sync').hidden = false
    } else {
      byId('error').textContent = error.message
      byId('error').hidden = false
    }
    clearTimeout(retry)
    retry = setTimeout(refresh, 2000)
  } finally {
    clearTimeout(timeout)
    if (loading === controller) {
      loading = null
      if (queued) {
        queued = false
        refresh()
      }
    }
  }
}

function navigate() {
  routeVersion++
  if (loading) loading.abort()
  loading = null
  queued = false
  clearTimeout(retry)
  filter = ''
  boardStatus = ''
  agentFilter = ''
  issueSection = 'graph'
  inspected = null
  executionMode = false
  current = null
  project = null
  issues = null
  byId('count').textContent = ''
  byId('new').disabled = true
  drawer.close()
  editor.close()
  projectEditor.close()
  workspaceEditor.close()
  memberEditor.close()
  issueEditor.close()
  dependencyEditor.close()
  compareEditor.close()
  main.innerHTML = 'Loading issues…'
  refresh()
}

async function loadMembers() {
  const version = routeVersion
  const path = 'workspaces/' + workspace.id
  const members = await api(path + '/members')
  if (version !== routeVersion) return
  byId('member-list').innerHTML = members.map(member => `<p><strong>${esc(member.actor)}</strong>
    · ${esc(member.role)} <small>${projects.filter(p => member.project_ids.includes(p.id)).map(p => esc(p.code)).join(', ')}</small></p>`).join('')
  byId('credentials').hidden = !workspace.local_credentials
  if (workspace.local_credentials) {
    const agents = members.filter(m => m.kind === 'agent' && m.project_ids.length)
    byId('credential-agent').replaceChildren(...agents.map(m => new Option(m.actor, m.actor)))
    byId('issue-credential').disabled = !agents.length
    await loadCredentials()
  }
}

async function loadCredentials() {
  const version = routeVersion
  const items = await api('workspaces/' + workspace.id + '/credentials')
  if (version !== routeVersion) return
  byId('credential-list').innerHTML = items.map(key => `
    <div class="row"><span>${esc(key.actor)} · #${key.id}
    <small>${key.expires_at ? new Date(key.expires_at).toLocaleDateString() : 'No expiry'}</small></span>
    ${key.revoked_at ? 'Revoked' : '<button data-revoke="' + key.id + '">Revoke</button>'}</div>`).join('')
}

async function changeCredential(button, path, data) {
  const version = routeVersion
  button.disabled = true
  byId('credential-error').textContent = ''
  try {
    const result = await api('workspaces/' + workspace.id + '/credentials' + path, data)
    if (version !== routeVersion || !memberEditor.open) return
    if (result.token) {
      byId('token-value').value = result.token
      byId('token-result').hidden = false
      byId('token-value').select()
    }
    await loadCredentials()
  } catch (error) {
    if (version === routeVersion) byId('credential-error').textContent = error.message
  } finally {
    button.disabled = false
  }
}

byId('issue-credential').onclick = event => changeCredential(event.target, '', {
  actor: byId('credential-agent').value,
  lifetime_days: Number(byId('credential-days').value) || null
})
byId('credential-list').onclick = event => {
  const button = event.target.closest('[data-revoke]')
  if (button) changeCredential(button, '/' + button.dataset.revoke + '/revoke', {})
}
memberEditor.onclose = () => {
  byId('token-value').value = ''
  byId('token-result').hidden = true
}
byId('members').onclick = async () => {
  byId('member-form').reset()
  byId('credentials').hidden = true
  byId('credential-error').textContent = ''
  byId('credential-days').value = ''
  byId('member-message').textContent = ''
  byId('grant-list').innerHTML = projects.map(p =>
    `<label><input type="checkbox" value="${p.id}">${esc(p.name)}</label>`).join('')
  byId('role').querySelector('[value="admin"]').hidden = workspace.role !== 'owner'
  byId('grants').hidden = false
  memberEditor.showModal()
  try {
    await loadMembers()
  } catch (error) {
    byId('member-message').textContent = error.message
  }
}
byId('role').onchange = () => { byId('grants').hidden = byId('role').value === 'admin' }
byId('cancel-members').onclick = () => memberEditor.close()
byId('member-form').onsubmit = event => {
  const role = byId('role').value
  const project_ids = role === 'admin' ? [] : Array.from(byId('grant-list').querySelectorAll(':checked'), input => Number(input.value))
  submit(event, 'workspaces/' + workspace.id + '/members', 'member-message', {
    kind: role === 'agent' ? 'agent' : 'human', project_ids
  }, () => {
    memberEditor.close()
    refresh()
  })
}

picker.onchange = () => {
  if (picker.value === 'new') {
    picker.value = String(workspace.id)
    workspaceEditor.showModal()
  } else {
    location.hash = 'workspace/' + picker.value
  }
}
byId('cancel-workspace').onclick = () => workspaceEditor.close()
byId('workspace-form').onsubmit = event => submit(event, 'workspaces', 'workspace-message', {}, result => {
  workspaceEditor.close()
  byId('workspace-form').reset()
  location.hash = 'workspace/' + result.id
})
byId('new-project').onclick = () => projectEditor.showModal()
byId('cancel-project').onclick = () => projectEditor.close()
byId('project-form').onsubmit = event => submit(event, 'workspaces/' + workspace.id + '/projects', 'project-message', {}, result => {
  projectEditor.close()
  byId('project-form').reset()
  location.hash = projectLink(result.id, 'board')
})
byId('new').onclick = newIssue
byId('cancel').onclick = () => editor.close()
byId('form').onsubmit = event => submit(event, 'workspaces/' + workspace.id + '/projects/' + destination.value + '/issues', 'message', {}, result => {
  editor.close()
  byId('form').reset()
  location.hash = projectLink(result.project_id, 'issue/' + result.issue)
})
function editIssue() {
  const form = byId('issue-form')
  const active = current.runs.some(run => !run.ended)
  const next = {
    Backlog: ['Ready', 'Cancelled'], Ready: ['Backlog', 'Blocked', 'Cancelled'],
    'In progress': ['In review', 'Blocked', 'Cancelled'], 'In review': ['In progress', 'Blocked', 'Cancelled'],
    Blocked: [active ? 'In progress' : 'Ready', 'Cancelled'], Done: ['Ready'], Cancelled: ['Ready']
  }
  byId('issue-status').replaceChildren(...[current.status, ...next[current.status]].map(status => new Option(status, status)))
  for (const name of ['title','description','priority','assignee','acceptance_criteria','status']) {
    form.elements[name].value = current[name] || ''
  }
  form.elements.assignee.disabled = active
  form.elements.reason.value = ''
  byId('edit-message').textContent = ''
  const version = current.version
  form.onsubmit = event => submit(event, issuePath() + '/' + current.id, 'edit-message', {version}, () => {
    issueEditor.close()
    refresh()
  }, 'PATCH')
  issueEditor.showModal()
}

function editDependency(remove) {
  const form = byId('dependency-form')
  form.reset()
  const choices = issues.filter(issue => remove ? issue.id === remove :
    issue.id !== current.id && !current.blockers.some(blocker => blocker.id === issue.id))
  byId('blocker').replaceChildren(...choices.map(issue => new Option(issue.key + ' · ' + issue.title, issue.id)))
  form.querySelector('.primary').textContent = remove ? 'Remove blocker' : 'Add blocker'
  byId('dependency-message').textContent = choices.length ? '' : 'No other issues available.'
  const version = current.version
  form.onsubmit = event => submit(event, issuePath() + '/' + current.id + '/dependencies', 'dependency-message',
    {version, blocker: Number(byId('blocker').value), remove: Boolean(remove)}, () => {
      dependencyEditor.close()
      refresh()
    })
  dependencyEditor.showModal()
}

byId('cancel-edit').onclick = () => issueEditor.close()
byId('cancel-dependency').onclick = () => dependencyEditor.close()
async function downloadIssue(format) {
  const version = routeVersion
  const result = await api(issuePath() + '/' + current.id + '/export?format=' + format)
  if (version !== routeVersion) return
  const contents = format === 'json' ? JSON.stringify(result, null, 2) : result.markdown
  const blob = new Blob([contents], {type: format === 'json' ? 'application/json' : 'text/markdown'})
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = current.key + (format === 'json' ? '.json' : '.md')
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

main.onclick = event => {
  if (event.target.dataset.agent !== undefined) {
    const name = agents[event.target.dataset.agent].actor
    location.hash = projectLink(project.id, 'board/agent/' + encodeURIComponent(name))
    return
  }
  const section = event.target.dataset.section
  if (section) {
    issueSection = section
    renderIssue()
    main.querySelector('[data-section="' + section + '"]').focus()
    return
  }
  if (event.target.dataset.evidence) return revealEvidence(event.target.dataset.evidence)
  const status = event.target.closest('[data-status]')
  if (status) {
    boardStatus = status.dataset.status === boardStatus ? '' : status.dataset.status
    renderList('board')
    main.querySelector('[data-status="' + boardStatus + '"]').focus()
    return
  }
  if (event.target.dataset.export) return downloadIssue(event.target.dataset.export).catch(error => {
    byId('error').textContent = error.message
    byId('error').hidden = false
  })
  const record = event.target.closest('[data-record]')
  if (record) return inspectRecord(Number(record.dataset.record), Number(record.dataset.option))
  if (event.target.dataset.compare) return compare(Number(event.target.dataset.compare))
  if (event.target.id === 'toggle-graph' || event.target.id === 'execution') {
    executionMode = event.target.id === 'execution'
  }
  else if (event.target.id === 'history-toggle') showHistory = !showHistory
  else if (event.target.id === 'discard-toggle') showDiscarded = !showDiscarded
  else if (event.target.id === 'zoom-out') zoom = Math.max(75, zoom - 25)
  else if (event.target.id === 'zoom-in') zoom = Math.min(150, zoom + 25)
  if (['toggle-graph','execution','history-toggle','discard-toggle','zoom-out','zoom-in'].includes(event.target.id)) {
    renderIssue()
    byId(event.target.id).focus()
    return
  }
  if (event.target.id === 'edit-issue') return editIssue()
  if (event.target.id === 'add-blocker') return editDependency()
  if (event.target.dataset.remove) return editDependency(Number(event.target.dataset.remove))
  const button = event.target.closest('[data-decision]')
  if (button) openDecision(button.dataset.decision).catch(error => {
    byId('error').textContent = error.message
    byId('error').hidden = false
  })
}
for (const panel of [drawer, compareEditor]) {
  panel.onclick = event => {
    if (event.target.dataset.evidence) revealEvidence(event.target.dataset.evidence)
    if (event.target.dataset.compare) compare(Number(event.target.dataset.compare))
  }
}
window.onhashchange = navigate
navigate()
const updates = new EventSource(apiRoot + 'updates')
updates.onmessage = refresh
let loadedVersion
updates.addEventListener('reload', event => {
  if (loadedVersion && loadedVersion !== event.data) {
    const timer = setInterval(() => {
      if (document.querySelector('dialog[open], form .primary:disabled')) return
      clearInterval(timer)
      location.reload()
    }, 250)
  }
  loadedVersion = event.data
})
updates.onerror = () => {
  byId('sync').textContent = 'Reconnecting…'
  byId('sync').hidden = false
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refresh()
})
window.addEventListener('pageshow', event => {
  if (event.persisted) refresh()
})
setInterval(() => {
  if (updates.readyState !== EventSource.OPEN) refresh()
}, 3000)
