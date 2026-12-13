const { chromium } = await import(
  'file:///C:/Users/CY/AppData/Local/npm-cache/_npx/705bc6b22212b352/node_modules/playwright/index.mjs'
);
(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('pageerror', e => errors.push('PAGEERROR: ' + e.message));
  await page.goto('file:///D:/Projects/TechAtlas/prototype/index.html', { waitUntil: 'load' });
  await page.waitForTimeout(1200);
  const res = await page.evaluate(() => {
    const out = [];
    switchView('settings');
    ['gov','sources','models','search'].forEach(t => switchSettingsTab(t));
    ['deepseek','kimi','minimax','qwen','zai','ollama'].forEach(id => {
      openProviderDetail(id);
      const svg = document.querySelector('#providerDetailView .provider-icon svg');
      const grad = svg && svg.querySelector('linearGradient');
      const path = svg && svg.querySelector('path');
      out.push({ id, hasSvg: !!svg, fillOk: path ? (path.getAttribute('fill') || '').includes(grad ? grad.id : '#') || !grad : false });
      closeProviderDetail();
    });
    const ids = [...document.querySelectorAll('[id]')].map(e => e.id);
    const dups = [...new Set(ids.filter((id, i) => ids.indexOf(id) !== i))];
    switchView('domain');
    switchDomainTab('pool');
    const poolText = document.getElementById('view-domain')?.innerText || '';
    const candidateFilterRemoved =
      !poolText.includes('待策展') && !poolText.includes('需处理');
    switchDomainTab('knowledge');
    const knowledgeText = document.getElementById('view-domain')?.innerText || '';
    const knowledgeChipsAdded =
      (knowledgeText.includes('有原文证据') || knowledgeText.includes('AI 推断')) &&
      (knowledgeText.includes('待确认') || knowledgeText.includes('整合中') || knowledgeText.includes('整合失败'));
    const knowledgeSynced =
      knowledgeText.includes('全部领域') &&
      knowledgeText.includes('查看整合方案') &&
      knowledgeText.includes('确认加入') &&
      knowledgeText.includes('重试整合') &&
      knowledgeText.includes('仅新增孤岛') &&
      knowledgeText.includes('编辑') &&
      knowledgeText.includes('忽略');
    const knowledgeEntityCentric =
      knowledgeText.includes('待入图实体 · Nodes') &&
      knowledgeText.includes('随实体入图的关系') &&
      knowledgeText.includes('独立待入图关系 · Edges') &&
      !knowledgeText.includes('确认关系时会自动带同组端点；整合建议可逐项勾选');
    let relationSelectionWorks = false;
    const entityWithRelations = knowledgeItemsFor(null).find(
      (item) =>
        item.kind === 'ENTITY' &&
        knowledgeRelationsForEntity(item, knowledgeItemsFor(item.domain_id)).length > 0,
    );
    if (entityWithRelations) {
      const entityItems = knowledgeItemsFor(entityWithRelations.domain_id);
      const relation = knowledgeRelationsForEntity(entityWithRelations, entityItems)[0];
      const relationKey = `${relation.kind}:${relation.id}`;
      const before = knowledgeRelationSelected(relation, entityWithRelations, entityItems);
      toggleKnowledgeRelation(relationKey, !before);
      const after = knowledgeRelationSelected(relation, entityWithRelations, entityItems);
      relationSelectionWorks = after === !before;
      toggleKnowledgeRelation(relationKey, before);
    }
    let knowledgePreviewVisible = false;
    const readyItem = knowledgeItemsFor(null).find(
      (item) => item.integration && item.integration.status === 'READY',
    );
    if (readyItem) {
      const readyKey = `${readyItem.kind}:${readyItem.id}`;
      toggleKnowledgePreview(readyKey);
      const previewText = document.getElementById('view-domain')?.innerText || '';
      knowledgePreviewVisible =
        previewText.includes('整合方案（勾选后确认应用）') &&
        Boolean(document.querySelector('#view-domain svg[aria-label="整合方案预览"]'));
      toggleKnowledgePreview(readyKey);
    }
    switchDomainTab('seeds');
    const seedText = document.getElementById('view-domain')?.innerText || '';
    const seedCoverageAdded =
      seedText.includes('信源覆盖') &&
      seedText.includes('核心源') &&
      seedText.includes('补充缺失类别') &&
      seedText.includes('恢复候选') &&
      seedText.includes('重新评估');
    switchView('ops');
    const opsTabsText = document.getElementById('view-ops')?.innerText || '';
    const opsTabsRendered =
      opsTabsText.includes('运行状态') &&
      opsTabsText.includes('内容变更') &&
      opsTabsText.includes('只读');
    switchOpsTab('changes');
    const opsChangesDefaultText = document.getElementById('view-ops')?.innerText || '';
    const opsChangesDefault =
      DATA.contentChanges.length === 17 &&
      opsChangesDefaultText.includes('共 14 条') &&
      opsChangesDefaultText.includes('加载更多') &&
      opsChangesDefaultText.includes('全部领域') &&
      opsChangesDefaultText.includes('全部类型');
    changeOpsChangeDays(7);
    const opsChanges7Text = document.getElementById('view-ops')?.innerText || '';
    const opsChanges7 = opsChanges7Text.includes('共 11 条');
    changeOpsChangeDays(90);
    const opsChanges90BeforeText = document.getElementById('view-ops')?.innerText || '';
    const opsChangesLoadMore = opsChanges90BeforeText.includes('加载更多');
    loadMoreOpsChanges();
    const opsChanges90Text = document.getElementById('view-ops')?.innerText || '';
    const opsChanges90 =
      opsChangesLoadMore &&
      opsChanges90Text.includes('共 17 条') &&
      opsChanges90Text.includes('已忽略') &&
      Boolean(document.querySelector('#view-ops a[target="_blank"]')) &&
      !opsChanges90Text.includes('加载更多');
    changeOpsChangeDomain('dom-snn');
    const opsChangesDomainText = document.getElementById('view-ops')?.innerText || '';
    const opsChangesDomain = opsChangesDomainText.includes('共 1 条');
    changeOpsChangeDomain('');
    changeOpsChangeDays(30);
    changeOpsChangeKind('SYSTEM');
    const opsChangesKindText = document.getElementById('view-ops')?.innerText || '';
    const opsChangesKind = opsChangesKindText.includes('共 4 条');
    changeOpsChangeKind('');
    switchOpsTab('runtime');
    toggleOpsExecutionUnit('knowledge_extraction');
    const opsRuntimeText = document.getElementById('view-ops')?.innerText || '';
    const opsRuntimeDetails =
      opsRuntimeText.includes('模型 288.0 秒') &&
      opsRuntimeText.includes('6.4k tokens') &&
      opsRuntimeText.includes('仅显示最近 3 条异常运行。');
    toggleOpsExecutionUnit('knowledge_extraction');
    return {
      out,
      dups,
      candidateFilterRemoved,
      knowledgeChipsAdded,
      knowledgeSynced,
      knowledgeEntityCentric,
      relationSelectionWorks,
      knowledgePreviewVisible,
      seedCoverageAdded,
      opsTabsRendered,
      opsChangesDefault,
      opsChanges7,
      opsChanges90,
      opsChangesDomain,
      opsChangesKind,
      opsRuntimeDetails,
    };
  });
  console.log(JSON.stringify(res, null, 2));
  console.log('ERRORS:', errors);
  await browser.close();
})();
