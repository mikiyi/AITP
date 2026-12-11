<template>
  <div class="page">
    <div class="page-header">
      <h2 class="page-title">
        {{ spec?.label ?? capability }}
        <el-tag v-if="spec" size="small" effect="plain" class="cap-tag">{{ spec.goal }}</el-tag>
      </h2>
      <div class="toolbar" style="margin: 0">
        <ProjectSwitcher />
        <el-button v-if="fromPipeline" :icon="Back" @click="router.back()">返回流水线</el-button>
        <el-button :icon="Back" @click="router.push('/lab')">返回实验室</el-button>
      </div>
    </div>

    <p v-if="spec" class="cap-sub">
      <span class="cap-sub__prompt">{{ dataMode === 'files' ? '本地构造' : dataMode === 'samples' ? '本地脱敏' : dataMode === 'pool' ? '共享复用' : spec.promptCode }}</span>
      <span class="cap-sub__desc">{{ capSubDesc }}</span>
    </p>

    <!-- 测试数据生成分两条路径：SQL 走大模型，文件走本地构造，两者输入完全不同 -->
    <el-radio-group
      v-if="capability === 'test_data_generation'"
      v-model="dataMode"
      class="cap-mode"
      size="small"
    >
      <el-radio-button value="sql">SQL 造数</el-radio-button>
      <el-radio-button value="files">测试文件生成</el-radio-button>
      <el-radio-button value="samples">脱敏样本</el-radio-button>
      <el-radio-button value="pool">数据池</el-radio-button>
    </el-radio-group>

    <TestDataFilesPanel v-if="dataMode === 'files'" :module-id="moduleId" />
    <TestDataSamplesPanel v-else-if="dataMode === 'samples'" />
    <TestDataPoolPanel v-else-if="dataMode === 'pool'" />

    <div v-else class="cap-layout">
      <div class="panel panel-pad cap-input">
        <el-form label-width="120px" label-position="right">
          <el-form-item label="功能点">
            <el-select v-model="moduleId" clearable filterable placeholder="选择功能点（可选）">
              <el-option
                v-for="item in moduleOptions"
                :key="item.id"
                :label="item.path"
                :value="item.id"
              />
            </el-select>
          </el-form-item>

          <el-form-item label="版本">
            <el-select v-model="versionId" clearable filterable placeholder="采纳资产时自动带上该版本">
              <el-option
                v-for="item in versionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>

          <el-form-item v-for="field in fields" :key="field.name">
            <template #label>
              <span class="cap-field-label">
                <span class="cap-field-label__text">{{ field.label }}</span>
                <el-tag
                  v-if="isOptionalVariable(field.name)"
                  size="small"
                  type="info"
                  effect="plain"
                  class="cap-field-optional"
                >
                  选填
                </el-tag>
              </span>
            </template>
            <el-select
              v-if="field.type === 'select'"
              v-model="values[field.name]"
              class="cap-field-select"
              :placeholder="field.placeholder ?? '请选择'"
            >
              <el-option
                v-for="option in visibleOptions(field, formContext)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-select
              v-else-if="field.type === 'multiselect'"
              v-model="multiValues[field.name]"
              class="cap-field-select"
              multiple
              collapse-tags
              collapse-tags-tooltip
              :placeholder="field.placeholder ?? '可多选'"
            >
              <el-option
                v-for="option in visibleOptions(field, formContext)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-autocomplete
              v-else-if="field.type === 'project'"
              v-model="values[field.name]"
              class="cap-field-select"
              :fetch-suggestions="projectSuggestions"
              :trigger-on-focus="true"
              clearable
              :placeholder="field.placeholder ?? '下拉选择或直接输入项目名称'"
            />
            <el-input
              v-else-if="field.type === 'textarea'"
              v-model="values[field.name]"
              type="textarea"
              :rows="field.rows ?? 6"
              :placeholder="textareaHint(field.placeholder)"
            />
            <el-input
              v-else-if="field.type === 'number'"
              v-model="values[field.name]"
              type="number"
              :placeholder="field.placeholder"
            />
            <el-input v-else v-model="values[field.name]" :placeholder="field.placeholder" />
            <JsonInputTools
              v-if="field.type === 'textarea' && isJsonField(field)"
              v-model="values[field.name]"
            />
          </el-form-item>

          <el-form-item v-if="capability === 'xmind_to_case'" label="XMind 文件">
            <el-upload
              :show-file-list="false"
              :http-request="uploadXmind"
              accept=".xmind"
            >
              <el-button :icon="Upload" :loading="parsing">上传 .xmind</el-button>
            </el-upload>
            <el-button link type="primary" :loading="parsing" @click="parseOutlineText">
              解析粘贴的大纲
            </el-button>
          </el-form-item>

          <el-form-item label="附件">
            <div class="cap-attachments">
              <div class="cap-attachments__actions">
                <el-upload
                  :show-file-list="false"
                  :http-request="uploadDocumentFile"
                  :accept="DOC_ACCEPT"
                >
                  <el-button :icon="Document" :loading="importing">导入文档</el-button>
                </el-upload>
                <el-upload
                  :show-file-list="false"
                  :http-request="uploadImageFile"
                  :accept="IMAGE_ACCEPT"
                >
                  <el-button :icon="Picture" :loading="uploadingImage">上传图片</el-button>
                </el-upload>
                <span class="cap-attachments__hint">也可直接 Ctrl+V 粘贴图片</span>
              </div>

              <div v-if="documents.length" class="cap-attachments__docs">
                <el-tag
                  v-for="item in documents"
                  :key="item.attachmentId"
                  size="small"
                  type="info"
                  effect="plain"
                  class="cap-attachments__doc"
                >
                  {{ item.fileName }}（{{ item.chars }} 字）
                </el-tag>
              </div>

              <div v-if="images.length" class="cap-attachments__list">
                <div v-for="item in images" :key="item.attachmentId" class="cap-attachment">
                  <img :src="item.previewUrl" class="cap-attachment__thumb" alt="附件预览" />
                  <div class="cap-attachment__meta">
                    <span class="cap-attachment__name">{{ item.fileName }}</span>
                    <el-tag
                      size="small"
                      :type="item.watermarkApplied ? 'success' : 'info'"
                      effect="plain"
                    >
                      {{ item.watermarkApplied ? '已去水印' : '未发现水印' }}
                    </el-tag>
                  </div>
                  <el-button link type="danger" @click="removeImage(item.attachmentId)">移除</el-button>
                </div>
              </div>
            </div>
          </el-form-item>

          <el-form-item v-if="templateKind" label="产出物模板">
            <div class="cap-template">
              <el-switch v-model="useTemplate" @change="onTemplateToggle" />
              <template v-if="useTemplate">
                <el-select
                  v-model="templateId"
                  class="cap-template__select"
                  placeholder="选择同类模板"
                  :loading="templateLoading"
                >
                  <el-option
                    v-for="item in templateOptions"
                    :key="item.id"
                    :label="item.name"
                    :value="item.id"
                  >
                    <span>{{ item.name }}</span>
                    <span class="cap-template__kind">{{ item.kindLabel }}</span>
                  </el-option>
                </el-select>
                <el-button link type="primary" @click="router.push('/settings/templates')">
                  管理模板
                </el-button>
              </template>
              <span class="cap-template__hint">
                开启后 AI 按模板的文档风格、格式与字号输出，产出可直接导出
              </span>
            </div>
          </el-form-item>

          <PromptOptimizer
            v-model="values[primaryField]"
            :capability="capability"
          />

          <el-form-item>
            <div class="cap-actions">
              <el-button
                type="primary"
                :icon="Promotion"
                :loading="running"
                @click="run"
              >
                执行
              </el-button>
              <el-button
                v-if="running"
                :icon="CircleClose"
                :loading="stopping"
                @click="stop"
              >
                停止
              </el-button>
              <span class="cap-actions__hint">执行结果在右侧产出区，复制 / 采纳 / 入库都在那边</span>
            </div>
          </el-form-item>
        </el-form>

        <el-alert
          v-if="egressWarning"
          type="warning"
          :closable="false"
          show-icon
          :title="egressWarning"
          class="egress-alert"
        />
        <el-alert
          v-if="reviewRequired"
          type="warning"
          :closable="false"
          show-icon
          title="【需人工复核】结论含 P0/P1 或提示词测试结果，采纳前请人工确认"
          class="egress-alert"
        />
      </div>

      <div class="panel panel-pad cap-output">
        <div class="cap-output__head">
          <el-radio-group v-model="outputTab" size="small">
            <el-radio-button value="current">本次产出</el-radio-button>
            <el-radio-button value="history">历史产出（{{ historyTotal }}）</el-radio-button>
          </el-radio-group>

          <template v-if="outputTab === 'current'">
            <el-tag v-if="currentStatus" :type="currentStatus.type" size="small" effect="dark">
              {{ currentStatus.label }}
            </el-tag>
            <el-tag v-if="cancelled && !running" type="info" size="small">已取消</el-tag>
            <el-tag v-if="loadedRecordId" type="info" size="small">流水线产出 · 记录 #{{ loadedRecordId }}</el-tag>
            <el-tag v-if="adoptedSummary" type="success" size="small">已采纳：{{ adoptedSummary }}</el-tag>
            <el-tag v-if="maskNotice" type="success" effect="plain" size="small">
              {{ maskNotice }}
            </el-tag>
            <span v-if="model" class="muted">模型：{{ model }}</span>
            <span v-if="latencyMs" class="muted">耗时 {{ latencyMs }} ms</span>
            <el-button v-if="reasoning" link type="primary" @click="reasoningVisible = true">
              查看推理过程
            </el-button>
            <!-- 产出格式切换：默认 markdown，可切 JSON 看结构化原文 -->
            <el-radio-group
              v-if="output"
              v-model="outputViewFormat"
              size="small"
              class="cap-format-toggle"
            >
              <el-radio-button value="markdown">Markdown</el-radio-button>
              <el-radio-button value="json">JSON</el-radio-button>
            </el-radio-group>
          </template>
          <template v-else>
            <span class="muted">每次执行的原文都留在这里，可回看、复制、下载</span>
            <el-switch
              v-model="historyAllProjects"
              size="small"
              active-text="全部项目"
              inactive-text="本项目"
              inline-prompt
              @change="loadHistory(1)"
            />
            <el-button link :icon="Refresh" :loading="historyLoading" @click="loadHistory(historyPage)">
              刷新
            </el-button>
            <el-button
              v-if="history.length"
              link
              :type="compareMode ? 'primary' : 'default'"
              :icon="Sort"
              @click="toggleCompareMode"
            >
              {{ compareMode ? `已选 ${compareIds.length}/2 条` : '对比两轮' }}
            </el-button>
            <el-button
              v-if="compareMode && compareIds.length === 2"
              link
              type="primary"
              @click="openCompare"
            >
              开始对比
            </el-button>
          </template>
        </div>

        <el-alert
          v-if="outputTab === 'current' && outputIssue === 'interrupted'"
          type="warning"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="产出不完整：本次执行已中断或取消"
          description="采纳、导出等基于完整产出的操作已禁用。请重新生成；确需留档可先复制原文并自行核对截断位置。"
        >
          <el-button link type="warning" @click="copyInterruptedOutput">复制原文（需确认）</el-button>
        </el-alert>
        <el-alert
          v-else-if="outputTab === 'current' && outputIssue === 'invalid_json'"
          type="error"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="产出无法按 JSON 用例采纳"
          description="导出可能仍可用；请切换「查看原文」定位格式问题，或重新生成后再采纳。"
        >
          <el-button link type="primary" @click="outputViewFormat = 'markdown'">查看原文</el-button>
        </el-alert>
        <el-alert
          v-if="outputTab === 'current' && reviewUnknown && finished"
          type="warning"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="审核状态未知"
          description="本次落库的记录未带复核标记，请按强制人审能力处理：确认产出后再采纳/入库。"
        />
        <el-alert
          v-if="outputTab === 'current' && truncated && finished"
          type="warning"
          show-icon
          :closable="false"
          class="cap-output__issue"
          title="内容较长，已省略中段"
          description="流式缓冲超量/过期，产出中段被截断，当前展示不完整。请在「历史产出」里查看完整记录或重新生成。"
        />

        <!-- 产出物操作：都是对本次产出的处理，放在产出区而不是输入表单里 -->
        <div v-if="outputTab === 'current'" class="cap-output__actions">
          <el-button :icon="CopyDocument" :disabled="!output || interrupted" @click="copyOutput">复制</el-button>
          <el-button :icon="Download" :disabled="!output || interrupted" @click="download">下载</el-button>
          <el-button
            v-if="excelCapable"
            :icon="Grid"
            :loading="exportingExcel"
            :disabled="!finished || !output"
            @click="exportExcel"
          >
            导出 Excel
          </el-button>
          <el-button
            v-if="wordCapable"
            :icon="Document"
            :loading="exportingWord"
            :disabled="!finished || !output"
            @click="exportWord()"
          >
            导出 Word
          </el-button>
          <el-button
            v-if="capability === 'testpoint_generation'"
            :icon="Download"
            :loading="exportingXmind"
            :disabled="!finished || !mindNodes.length"
            @click="exportXmind"
          >
            导出 Xmind
          </el-button>
          <el-button :icon="Collection" :disabled="!finished || !output || rejected || isAdopted('knowledge')" @click="saveToKnowledge">
            加入知识库
          </el-button>
          <el-button :icon="DocumentAdd" :disabled="!finished || !output || rejected || isAdopted('requirement')" @click="openAdoptAsset('requirement')">
            添加需求
          </el-button>
          <el-button
            :icon="Warning"
            type="warning"
            plain
            :disabled="!finished || !output || rejected || isAdopted('bug')"
            @click="openAdoptAsset('bug')"
          >
            添加缺陷
          </el-button>
          <el-button :icon="Refresh" :disabled="!finished || !output || rejected || isAdopted('regression')" @click="openAdoptAsset('regression')">
            添加回归清单
          </el-button>
          <el-button
            v-if="capability === 'sql_analysis'"
            :icon="DataLine"
            :disabled="!finished || !output || rejected || isAdopted('sql_analysis')"
            @click="openAdoptAsset('sql')"
          >
            添加 SQL 分析
          </el-button>
          <el-button
            v-if="spec?.adoptable"
            type="success"
            :icon="Select"
            :disabled="!finished || !output || rejected || isAdopted('case')"
            @click="openAdopt"
          >
            采纳为用例
          </el-button>
          <el-button
            v-if="capability === 'report_generation'"
            type="success"
            :icon="Select"
            :disabled="!finished || !output || rejected || isAdopted('report')"
            @click="openAdoptReport"
          >
            采纳为报告
          </el-button>
          <el-button
            v-if="capability === 'test_data_generation' && dataMode === 'sql'"
            :icon="FolderAdd"
            type="success"
            :loading="importingSqlScript"
            :disabled="!finished || !output || rejected || isAdopted('sql_script')"
            @click="importToSqlScript"
          >
            添加为数据库脚本
          </el-button>
          <el-button
            v-if="capability === 'performance_script'"
            type="success"
            :icon="Odometer"
            :loading="importingScript"
            :disabled="!finished || !output || rejected || isAdopted('automation_script')"
            @click="askImportToAutomation('performance')"
          >
            加入性能测试
          </el-button>
          <el-button
            v-if="capability === 'automation_script'"
            type="success"
            :icon="FolderAdd"
            :loading="importingScript"
            :disabled="!finished || !output || rejected || isAdopted('automation_script')"
            @click="askImportToAutomation(automationCategory)"
          >
            添加为{{ automationScriptButtonLabel }}
          </el-button>
          <el-button
            v-if="canReject"
            type="danger"
            plain
            :icon="CircleClose"
            @click="rejectCurrent"
          >
            驳回
          </el-button>
        </div>

        <!-- 本次产出 -->
        <template v-if="outputTab === 'current'">
          <div v-if="running" class="cap-output__loading">
            <el-icon class="is-loading"><Loading /></el-icon>
            <span>{{ stopping ? '正在停止…' : '模型生成中…' }}</span>
          </div>

          <template v-if="!running">
            <div v-if="excelArtifact" class="cap-artifact">
              <el-icon :size="18" color="var(--el-color-success)"><Document /></el-icon>
              <div class="cap-artifact__body">
                <span class="cap-artifact__title">Excel 产出已生成</span>
                <span class="cap-artifact__meta">
                  {{ excelArtifact.filename }}
                  <template v-if="excelArtifact.count"> · {{ excelArtifact.count }} 条</template>
                </span>
              </div>
              <el-button type="success" size="small" :icon="Download" @click="downloadExcelArtifact">
                下载
              </el-button>
            </div>

            <!-- 所有能力默认看 markdown，JSON 类能力可在 markdown / JSON 间切换 -->
            <MarkdownView v-if="output && outputViewFormat === 'markdown'" :source="output" />
            <template v-else-if="output">
              <el-alert
                v-if="jsonParseFailed"
                type="warning"
                show-icon
                :closable="false"
                class="cap-output__issue"
                title="结构化解析失败"
                description="产出不是合法 JSON，已按原文展示；导出仍可按 Markdown 兜底，采纳需先修好格式。"
              />
              <pre class="cap-output__json">{{ prettyJson }}</pre>
            </template>
            <el-empty v-if="!output && !mindNodes.length" :description="emptyDescription" :image-size="80" />
          </template>

          <!-- 生成去重结论：参与判重的能力（含需求导入、测试点拆解）都在这里留痕 -->
          <div v-if="dedupInfo?.applicable" class="cap-dedup">
            <div class="cap-dedup__head">
              <span class="cap-dedup__title">生成去重</span>
              <el-tag size="small" effect="plain">{{ dedupInfo.modeLabel || dedupInfo.mode }}</el-tag>
              <el-tag v-if="dedupInfo.error" size="small" type="danger" effect="plain">判定失败</el-tag>
              <el-tag
                v-else-if="Number(dedupInfo.hitCount ?? 0) > 0"
                size="small"
                type="warning"
                effect="plain"
              >
                命中 {{ dedupInfo.hitCount }} {{ dedupInfo.unit || '条' }}
              </el-tag>
              <el-tag v-else size="small" type="success" effect="plain">未发现重复</el-tag>
              <span class="muted cap-dedup__hint">本地确定性计算 · 不烧模型额度</span>
            </div>
            <el-alert
              v-if="dedupInfo.error"
              type="error"
              show-icon
              :closable="false"
              :title="dedupInfo.error"
              class="cap-dedup__alert"
            />
            <div class="cap-dedup__metrics">
              <span class="muted">比对 <strong>{{ dedupInfo.compared ?? 0 }}</strong> 条</span>
              <span class="muted">基线 <strong>{{ dedupInfo.existingTotal ?? 0 }}</strong> 条</span>
              <span class="muted">疑似 <strong>{{ dedupInfo.suspectCount ?? 0 }}</strong></span>
              <span class="muted">摘除 <strong>{{ dedupInfo.droppedCount ?? 0 }}</strong></span>
            </div>
            <ul v-if="dedupInfo.notes?.length" class="cap-dedup__notes">
              <li v-for="(note, i) in dedupInfo.notes" :key="`dn-${i}`">{{ note }}</li>
            </ul>
            <el-table
              v-if="dedupInfo.items?.length"
              :data="dedupInfo.items"
              border
              size="small"
              max-height="240"
            >
              <el-table-column prop="title" label="产出标题" min-width="160" show-overflow-tooltip />
              <el-table-column label="撞上" min-width="140" show-overflow-tooltip>
                <template #default="scope">
                  {{ scope.row.matchedTitle || scope.row.matchedRef || '-' }}
                </template>
              </el-table-column>
              <el-table-column label="相似度" width="84" align="center">
                <template #default="scope">{{ similarityPercent(scope.row.similarity) }}</template>
              </el-table-column>
              <el-table-column label="来源" width="76" align="center">
                <template #default="scope">{{ dedupSourceText(scope.row.source) }}</template>
              </el-table-column>
              <el-table-column label="状态" width="88" align="center">
                <template #default="scope">
                  <el-tag size="small" :type="scope.row.dropped ? 'danger' : 'warning'" effect="plain">
                    {{ scope.row.dropped ? '已摘除' : '疑似重复' }}
                  </el-tag>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div v-if="refs.length" class="cap-refs">
            <span class="cap-refs__title">参考来源</span>
            <el-tag
              v-for="ref in refs"
              :key="ref.marker"
              class="cap-refs__item"
              type="info"
              effect="plain"
              @click="router.push(`/knowledge/${ref.articleId}`)"
            >
              [{{ ref.marker }}] {{ ref.title }}
            </el-tag>
          </div>
        </template>

        <!-- 历史产出：左侧列表 + 右侧原文 -->
        <div v-else class="cap-history">
          <div class="cap-history__side">
            <div v-if="history.length" class="cap-history__list">
              <button
                v-for="item in history"
                :key="item.id"
                type="button"
                class="cap-history__item"
                :class="{
                  'is-active': historyDetail?.id === item.id,
                  'is-compared': compareIds.includes(Number(item.id)),
                }"
                @click="compareMode ? toggleCompare(item) : openHistory(item)"
              >
                <div class="cap-history__item-top">
                  <span class="cap-history__time">{{ dateTimeText(item.createdAt) }}</span>
                  <el-tag size="small" :type="reviewTagType(item)" effect="plain">
                    {{ reviewText(item) }}
                  </el-tag>
                </div>
                <div class="cap-history__summary">{{ item.summary || '（无摘要）' }}</div>
                <div class="cap-history__meta">
                  <span>{{ item.model || '本地规则' }}</span>
                  <span v-if="item.latencyMs">{{ item.latencyMs }} ms</span>
                </div>
              </button>
            </div>
            <el-empty
              v-else-if="!historyLoading"
              description="还没有历史产出，执行一次后会出现在这里"
              :image-size="64"
            />

            <el-pagination
              v-if="historyTotal > HISTORY_PAGE_SIZE"
              small
              layout="prev, pager, next"
              :total="historyTotal"
              :page-size="HISTORY_PAGE_SIZE"
              :current-page="historyPage"
              class="cap-history__pager"
              @current-change="loadHistory"
            />
          </div>

          <div class="cap-history__view">
            <template v-if="historyDetail">
              <div class="cap-history__view-head">
                <div class="cap-history__view-meta">
                  <el-tag size="small" type="warning" effect="plain">历史记录</el-tag>
                  <span class="muted">{{ dateTimeText(historyDetail.createdAt) }}</span>
                  <span v-if="historyDetail.model" class="muted">模型：{{ historyDetail.model }}</span>
                  <span v-if="historyDetail.latencyMs" class="muted">耗时 {{ historyDetail.latencyMs }} ms</span>
                </div>
                <div class="cap-history__view-actions">
                  <el-button link :icon="CopyDocument" @click="copyHistory">复制</el-button>
                  <el-button link :icon="Download" @click="downloadHistory">下载 Markdown</el-button>
                  <el-button
                    v-if="excelCapable"
                    link
                    :icon="Grid"
                    :loading="exportingExcel"
                    :disabled="!historyDetail?.outputText"
                    @click="exportHistoryExcel"
                  >
                    导出 Excel
                  </el-button>
                  <el-button
                    v-if="wordCapable"
                    link
                    :icon="Document"
                    :loading="exportingWord"
                    :disabled="!historyDetail?.outputText"
                    @click="exportHistoryWord"
                  >
                    导出 Word
                  </el-button>
                  <el-button
                    v-if="capability === 'testpoint_generation' && historyMindNodes.length"
                    link
                    :icon="Download"
                    :loading="exportingXmind"
                    @click="exportHistoryXmind"
                  >
                    导出 Xmind
                  </el-button>
                  <el-button link type="primary" @click="router.push(`/lab/records/${historyDetail.id}`)">
                    执行详情
                  </el-button>
                </div>
              </div>

              <MarkdownView
                v-if="historyDetail.outputText && !historyIsJson"
                :source="historyDetail.outputText"
              />
              <pre v-else-if="historyDetail.outputText" class="cap-output__json">{{ prettyHistoryJson }}</pre>
              <el-empty
                v-else
                description="这条记录没有保存产出原文（旧版本记录），可查看执行详情"
                :image-size="80"
              />
            </template>
            <el-empty v-else description="选择左侧一条历史产出查看原文" :image-size="80" />
          </div>
        </div>
      </div>
    </div>

    <el-dialog v-model="compareVisible" title="两轮产出对比" width="760px" top="6vh">
      <div v-if="compareLoading" class="muted" style="padding: 24px 0; text-align: center">
        正在拉取两轮产出全文…
      </div>
      <template v-else-if="compareDiff">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          class="compare-summary"
          :title="`新增 ${compareDiff.added.length} · 删除 ${compareDiff.removed.length} · 修改 ${compareDiff.modified.length}`"
        />
        <template v-if="compareDiff.added.length">
          <h4 class="compare-group-title">新增</h4>
          <div v-for="(line, i) in compareDiff.added" :key="`a${i}`" class="compare-row compare-row--added">
            {{ line }}
          </div>
        </template>
        <template v-if="compareDiff.removed.length">
          <h4 class="compare-group-title">删除</h4>
          <div v-for="(line, i) in compareDiff.removed" :key="`r${i}`" class="compare-row compare-row--removed">
            {{ line }}
          </div>
        </template>
        <template v-if="compareDiff.modified.length">
          <h4 class="compare-group-title">修改</h4>
          <div v-for="(item, i) in compareDiff.modified" :key="`m${i}`" class="compare-row compare-row--modified">
            <span class="compare-before">{{ item.before }}</span>
            <span class="compare-arrow">→</span>
            <span class="compare-after">{{ item.after }}</span>
          </div>
        </template>
        <el-empty
          v-if="!compareDiff.added.length && !compareDiff.removed.length && !compareDiff.modified.length"
          description="两轮产出完全一致"
          :image-size="60"
        />
      </template>
    </el-dialog>

    <el-drawer v-model="reasoningVisible" title="推理过程" size="40%">
      <pre class="cap-output__json">{{ reasoning }}</pre>
    </el-drawer>

    <el-dialog
      v-model="adoptAssetVisible"
      :title="`添加为${ASSET_LABEL[adoptAssetTarget]}`"
      width="520px"
    >
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <el-select v-model="adoptAssetForm.projectId" placeholder="选择项目">
            <el-option
              v-for="item in appStore.projects"
              :key="item.id"
              :label="item.name"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="adoptAssetTarget !== 'regression'" label="版本">
          <el-select v-model="adoptAssetForm.versionId" placeholder="选择版本" clearable style="width: 100%">
            <el-option v-for="item in adoptVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="adoptAssetForm.title" maxlength="200" />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="产出正文会完整写入这条记录，可在对应列表继续编辑；导航栏会出现未读提醒"
      />
      <template #footer>
        <el-button @click="adoptAssetVisible = false">取消</el-button>
        <el-button type="primary" :loading="adoptingAsset" @click="confirmAdoptAsset">
          确认添加
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="knowledgeVisible" title="加入知识库" width="560px">
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <!-- 入池前必须确认归属：按项目过滤的知识库和待审池都靠这个字段 -->
          <el-select v-model="knowledgeForm.projectId" placeholder="选择项目">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="knowledgeForm.title" />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="knowledgeForm.category">
            <el-option
              v-for="item in categoryOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="标签">
          <el-input v-model="knowledgeForm.tags" placeholder="逗号分隔" />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="保存后进入待审核池，审核通过才计入数字资产"
      />
      <template #footer>
        <el-button @click="knowledgeVisible = false">取消</el-button>
        <el-button type="primary" :loading="savingKnowledge" @click="confirmSaveKnowledge">保存</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="scriptProjectVisible" title="确认脚本归属项目" width="480px">
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <!-- 脚本资产按项目归档：首次入库先确认归属，默认当前项目可改 -->
          <el-select v-model="scriptProjectId" placeholder="选择项目">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="脚本资产按项目归档；默认当前项目，可在这里改成别的项目。"
      />
      <template #footer>
        <el-button @click="scriptProjectVisible = false">取消</el-button>
        <el-button type="primary" :loading="importingScript" @click="confirmImportToAutomation">入库</el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="adoptVisible" title="采纳为测试用例" width="720px">
      <el-form label-width="80px">
        <el-form-item label="项目" required>
          <el-select v-model="adoptForm.projectId" placeholder="选择项目" @change="onAdoptProjectChange">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="adoptForm.versionId" placeholder="选择版本（可选）" clearable filterable>
            <el-option v-for="item in adoptCaseVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="需求">
          <el-select v-model="adoptForm.requirementId" placeholder="选择需求（可选）" clearable filterable>
            <el-option v-for="item in requirementOptions" :key="item.id" :label="item.title" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="功能点">
          <el-select v-model="adoptForm.moduleId" placeholder="选择功能点（可选）" clearable filterable>
            <el-option v-for="item in adoptModuleOptions" :key="item.id" :label="item.path" :value="item.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <div v-if="adoptDedupText" class="adopt-dedup">
        <span class="adopt-dedup__text">
          {{ adoptDedupText }}；疑似重复 {{ adoptSuspectRows.length }} 条已默认不勾选，
          确认过确实不是重复可以再一键恢复。
        </span>
        <el-button
          v-if="adoptSuspectRows.length"
          size="small"
          :type="adoptSuspectsRestored ? 'default' : 'warning'"
          @click="toggleAdoptSuspects"
        >
          {{ adoptSuspectsRestored ? '取消勾选疑似重复' : `一键恢复 ${adoptSuspectRows.length} 条` }}
        </el-button>
      </div>
      <div v-if="adoptTypeGroups.length" class="adopt-type-filter">
        <span class="adopt-type-filter__label">按类型勾选</span>
        <el-checkbox
          v-for="group in adoptTypeGroups"
          :key="group.type"
          :model-value="isTypeAllSelected(group.type)"
          :indeterminate="isTypePartial(group.type)"
          @change="toggleType(group.type)"
        >
          {{ caseTypeText(group.type) }}（{{ group.count }}）
        </el-checkbox>
      </div>
      <el-table
        ref="adoptTable"
        :data="adoptRows"
        size="small"
        border
        max-height="320"
        @selection-change="onAdoptSelectionChange"
      >
        <el-table-column type="selection" width="42" />
        <el-table-column label="用例标题" min-width="240">
          <template #default="scope">
            <div class="adopt-dup-title">
              <el-input v-model="scope.row.title" size="small" @input="onAdoptTitleEdit(scope.row)" />
              <el-tooltip
                v-if="scope.row.dupHit"
                :content="dupHitTip(scope.row.dupHit)"
                placement="top"
              >
                <el-tag size="small" type="warning" effect="plain">疑似重复</el-tag>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="来源" width="82">
          <template #default="scope">
            <el-tag size="small" :type="adoptOriginMeta(scope.row.origin).type" effect="plain">
              {{ adoptOriginMeta(scope.row.origin).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="100">
          <template #default="scope">{{ caseTypeText(scope.row.caseType) }}</template>
        </el-table-column>
        <el-table-column label="优先级" width="90">
          <template #default="scope">
            <el-tag size="small" :type="priorityTag(scope.row.priority)" effect="plain">
              {{ scope.row.priority }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="步骤数" width="80" align="right">
          <template #default="scope">{{ scope.row.steps?.length ?? 0 }}</template>
        </el-table-column>
        <el-table-column label="判定" width="150">
          <template #default="scope">
            <ReviewItemBar
              v-model:decision="scope.row.decision"
              :options="adoptReviewOptions"
            />
          </template>
        </el-table-column>
      </el-table>
      <el-alert
        v-if="adoptRows.length"
        type="warning"
        :closable="false"
        show-icon
        class="adopt-alert"
        :title="`AI 生成的用例需人工复核后再执行；本次已勾选 ${adoptSelection.length} 条，采纳后状态为「未执行」`"
      />
      <div v-if="adoptRows.length" class="adopt-revision">
        共 {{ adoptRows.length }} 条：AI 原样 {{ adoptOriginCounts.ai }} · 改过 {{ adoptOriginCounts.aiEdited }} · 手工 {{ adoptOriginCounts.manual }}
        （修订率 {{ Math.round(adoptRevisionRate * 100) }}%）
      </div>
      <el-empty v-if="!adoptRows.length" description="产出不是用例 JSON 数组，无法自动采纳" :image-size="80" />
      <template #footer>
        <el-button :icon="Plus" @click="addManualRow">手工新增一行</el-button>
        <el-button @click="adoptVisible = false">取消</el-button>
        <el-button
          type="primary"
          :loading="adopting"
          :disabled="!adoptSelection.length"
          @click="confirmAdopt"
        >
          采纳 {{ adoptSelection.length }} 条
        </el-button>
      </template>
    </el-dialog>
    <el-dialog v-model="reportAdoptVisible" title="采纳为测试报告" width="560px">
      <el-form label-width="90px">
        <el-form-item label="项目" required>
          <el-select v-model="reportForm.projectId" placeholder="选择项目" @change="onReportProjectChange">
            <el-option v-for="item in appStore.projects" :key="item.id" :label="item.name" :value="item.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="版本">
          <el-select v-model="reportForm.versionId" placeholder="选择版本（可选）" clearable filterable>
            <el-option v-for="item in reportVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="标题" required>
          <el-input v-model="reportForm.title" />
        </el-form-item>
        <el-form-item label="报告类型">
          <el-select v-model="reportForm.reportType">
            <el-option
              v-for="item in reportTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="统计周期">
          <el-date-picker
            v-model="reportPeriod"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始"
            end-placeholder="结束"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="AI 产出的二级标题会拆成报告章节；采纳后为草稿，发布前请人工复核"
      />
      <template #footer>
        <el-button @click="reportAdoptVisible = false">取消</el-button>
        <el-button type="primary" :loading="reportAdopting" @click="confirmAdoptReport">采纳</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="maskPreviewVisible"
      title="数据脱敏检查"
      width="480px"
      :close-on-click-modal="false"
      @closed="finishMaskPreview"
    >
      <div v-loading="maskPreviewLoading">
        <template v-if="maskPreview">
          <el-alert
            v-if="maskPreview.count > 0"
            type="warning"
            :closable="false"
            show-icon
            :title="`识别到 ${maskPreview.count} 处敏感信息，发送前会替换成占位文本`"
          />
          <el-alert
            v-else
            type="success"
            :closable="false"
            show-icon
            title="未识别到手机号、身份证、邮箱、银行卡号、API Key 或账号口令"
          />
          <div v-if="maskPreview.types.length" class="mask-preview">
            <div v-for="item in maskPreview.types" :key="item.code" class="mask-preview__row">
              <span>{{ item.label }}</span>
              <span class="muted">{{ item.count }} 处</span>
            </div>
          </div>
          <p class="muted mask-preview__note">
            只检查本次填写的内容；系统提示词与知识检索结果在发送前同样会自动脱敏。关闭本窗口会回到外发确认框。
          </p>
        </template>
      </div>
      <template #footer>
        <el-button type="primary" @click="maskPreviewVisible = false">知道了</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onActivated, onDeactivated, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import JsonInputTools from '@/components/JsonInputTools.vue'
import {
  Back,
  CircleClose,
  Collection,
  CopyDocument,
  Document,
  DataLine,
  DocumentAdd,
  Download,
  FolderAdd,
  Grid,
  Loading,
  Odometer,
  Picture,
  Plus,
  Promotion,
  Refresh,
  Select,
  Sort,
  Upload,
  Warning,
} from '@element-plus/icons-vue'
import MarkdownView from '@/components/MarkdownView.vue'
import ProjectSwitcher from '@/components/ProjectSwitcher.vue'
import PromptOptimizer from '@/components/PromptOptimizer.vue'
import ReviewItemBar from '@/components/ReviewItemBar.vue'
import TestDataFilesPanel from './TestDataFilesPanel.vue'
import TestDataSamplesPanel from './TestDataSamplesPanel.vue'
import TestDataPoolPanel from './TestDataPoolPanel.vue'
import { aiApi, automationApi, caseApi, knowledgeApi, labApi, moduleApi, projectVersionApi, recordApi, reportApi, requirementApi, sqlScriptApi, templateApi } from '@/api'
import { streamPost, type DegradeInfo } from '@/api/stream'
import type {
  AdoptCaseItem,
  AiRecord,
  DocTemplate,
  DocumentAttachment,
  ImageAttachment,
  KnowledgeRef,
  LabDedupConclusion,
  LabDedupHit,
  MaskInfo,
  MindNode,
  ModuleOption,
  Requirement,
} from '@/api/types'
import { useAppStore } from '@/stores/app'
import { useAiGuardStore } from '@/stores/aiGuard'
import { useBadgeStore } from '@/stores/badges'
import { DEFAULT_KNOWLEDGE_CATEGORY, useKnowledgeCategoryStore } from '@/stores/knowledgeCategory'
import { useLabStore } from '@/stores/lab'
import { textareaHint } from '@/utils/inputHints'
import { resolveRequirementText } from '@/utils/requirementDraft'
import { caseTypeText, dateTimeText } from '@/utils/format'
import { CAPABILITY_FORMS, optionPromptText, primaryFieldOf, visibleFields, visibleOptions } from './capabilityForms'
import { parseCaseArray, parseStructured, unwrapRecords } from '@/utils/casePayload'
import { testpointToMindNodes } from './mindmap'

const route = useRoute()
const router = useRouter()
const labStore = useLabStore()
const appStore = useAppStore()
const categoryStore = useKnowledgeCategoryStore()
const badgeStore = useBadgeStore()
const aiGuard = useAiGuardStore()

const capability = computed(() => String(route.params.capability ?? ''))
const spec = computed(
  () =>
    labStore.allCapabilities.find((item) => item.code === capability.value) ??
    labStore.capabilities.find((item) => item.code === capability.value) ??
    null,
)
const fields = computed(() => visibleFields(capability.value, values))
const moduleOptions = computed(() => labStore.moduleOptions)
const primaryField = computed(() => primaryFieldOf(capability.value))
/** 文件分支不经过模型，副标题要说清是本机构造，否则用户会以为在等 AI 产出。 */
const capSubDesc = computed(() =>
  dataMode.value === 'files'
    ? '按格式、大小与命名规则在本机批量生成测试文件，不联网、不经过大模型'
    : dataMode.value === 'samples'
      ? '导入生产样本后按字段规则在本机脱敏，只落脱敏副本；样本与方案都归当前项目'
      : dataMode.value === 'pool'
        ? '按项目维护可被多条用例 / 场景共享的数据集，引用写法 pool:名称，改池即改全部引用'
        : (spec.value?.promptDescription || spec.value?.goal || ''),
)

const values = reactive<Record<string, string>>({})

/** 判断能力字段是否承载 JSON 文本（按字段名/占位/标签识别）。 */
function isJsonField(field: { name: string; placeholder?: string; label?: string }): boolean {
  return `${field.name} ${field.placeholder ?? ''} ${field.label ?? ''}`.toUpperCase().includes('JSON')
}
/** 多选字段的选中项，单独存一份数组，提交时再拼成字符串。 */
const multiValues = reactive<Record<string, string[]>>({})
/** 单选与多选取值合并成联动判断的上下文，候选项的 showFor 要按平台数组收窄。 */
const formContext = computed<Record<string, string | string[]>>(() => ({ ...values, ...multiValues }))
const moduleId = ref<number | null>(null)
/** 本次产出归属的项目版本；采纳为需求/缺陷/用例/报告时自动带上。 */
const versionId = ref<number | null>(null)
const versionOptions = ref<Array<{ label: string; value: number }>>([])
/** 测试数据生成的三条路径：SQL 造数走大模型，文件走本机构造，样本走本地脱敏。 */
const dataMode = ref<'sql' | 'files' | 'samples' | 'pool'>('sql')

const running = ref(false)
/** 本次执行是否由用户主动停止：停止后再收到错误帧不该当成失败弹红条。 */
const cancelled = ref(false)
const stopping = ref(false)
let streamAbort: AbortController | null = null
let activeTaskId: number | null = null
/** 执行代际：换能力 / 重新执行时 +1，旧流迟到的帧按代际丢弃，不污染新一轮产出。 */
let runSeq = 0
/** 历史详情请求代际：连续点两条历史时，慢的那条响应回来不能覆盖后点的。 */
let historySeq = 0
const output = ref('')
const loadedRecordId = ref<number | null>(null)
/** 从流水线「处理产出」跳进来：页头给「返回流水线」，别让人只能回实验室重找。 */
const fromPipeline = computed(() => route.query.from === 'pipeline')
const reasoning = ref('')
const reasoningVisible = ref(false)
const model = ref('')
const latencyMs = ref(0)
const egressWarning = ref('')
const reviewRequired = ref(false)
/** 回落帧没带回落库记录时的标记：复核状态未知按强制人审处理（宁可多审，不可漏审）。 */
const reviewUnknown = ref(false)
/** 后端缓冲过期/超量时 truncated:true：产出被削头削尾，需明确告知用户。 */
const truncated = ref(false)
/** 本次产出已驳回（终态）：驳回后不可再采纳，驳回原因写入审计。 */
const rejected = ref(false)
/** 本次产出已采纳过的资产类别：按钮直接禁用，后端 claim_adoption 幂等兜底双保险。 */
const adoptedTargets = ref<string[]>([])
/** 已采纳类别的摘要文案，产出区头部一次性展示（如「用例 × 5、需求」）。 */
const adoptedSummaries = ref<string[]>([])
const adoptedSummary = computed(() => adoptedSummaries.value.join('、'))
/** 产出状态轨：生成中 → 待你审核 → 已采纳 / 生成完成，一眼看清这条产出卡在哪一步。 */
const currentStatus = computed<{ label: string; type: 'success' | 'danger' | 'warning' | 'info' | 'primary' } | null>(() => {
  if (running.value) {
    return { label: stopping.value ? '正在停止…' : '生成中', type: 'primary' }
  }
  if (cancelled.value) {
    return null
  }
  if (!finished.value) {
    return null
  }
  if (rejected.value) {
    return { label: '已驳回', type: 'danger' }
  }
  if (adoptedSummaries.value.length) {
    return { label: `已采纳（${adoptedSummary.value}）`, type: 'success' }
  }
  if (reviewRequired.value) {
    return { label: '待你审核', type: 'warning' }
  }
  return { label: '生成完成', type: 'success' }
})
const refs = ref<KnowledgeRef[]>([])
const maskInfo = ref<MaskInfo | null>(null)
/** GAP-29：本次产出的去重结论，由 done 帧带回；换产出必须跟着重置，否则旧判定会勾新行。 */
const dedupInfo = ref<LabDedupConclusion | null>(null)
const maskNotice = computed(() => {
  const info = maskInfo.value
  if (!info?.applied || !info.count) {
    return ''
  }
  return `已自动脱敏 ${info.count} 处：${info.types.map((item) => `${item.label}×${item.count}`).join('、')}`
})
const parsing = ref(false)
/** 本次执行是否已正常收尾；流式过程中产出可能还是半个 JSON，不允许采纳。 */
const finished = ref(false)
/** xmind 解析出来的树，用于脑图展示与按节点生成用例。 */
const xmindTree = ref<MindNode[]>([])

/* ---- 产出物模板 ---- */

/** 能力 → 可用的模板类别；空表示该能力不支持模板。 */
const TEMPLATE_KIND: Record<string, 'case' | 'report' | 'mindmap'> = {
  case_generation: 'case',
  xmind_to_case: 'case',
  api_test_design: 'case',
  report_generation: 'report',
  testpoint_generation: 'mindmap',
}

/** 支持导出 Excel 的能力。 */
const EXCEL_CAPABILITIES = ['case_generation', 'xmind_to_case', 'api_test_design']
/** 支持导出 Word 的能力：用例类 + 报告。 */
const WORD_CAPABILITIES = [...EXCEL_CAPABILITIES, 'report_generation']

const templateKind = computed(() => TEMPLATE_KIND[capability.value] ?? '')
const excelCapable = computed(() => EXCEL_CAPABILITIES.includes(capability.value))
const wordCapable = computed(() => WORD_CAPABILITIES.includes(capability.value))

/**
 * 产出是否不完整：用户主动停止（cancelled）且流没有正常收尾（finished）。
 * 有产出才算「截断」——停在首个增量前的空产出不需要告警。
 */
const interrupted = computed(
  () => cancelled.value && !finished.value && Boolean(output.value.trim()),
)

/** 产出区顶部的问题告警：截断优先于 JSON 判型失败；空串表示没有需要打扰用户的问题。 */
const outputIssue = computed<'' | 'interrupted' | 'invalid_json'>(() => {
  if (interrupted.value) {
    return 'interrupted'
  }
  // 只对「可采纳为用例」的能力做 JSON 判型：报告/分析类产出本来就是 Markdown
  if (
    finished.value &&
    excelCapable.value &&
    output.value.trim() &&
    !parseCaseArray(output.value).length
  ) {
    return 'invalid_json'
  }
  return ''
})

const useTemplate = ref(false)
const templateId = ref<number | null>(null)
const templateOptions = ref<DocTemplate[]>([])
const templateLoading = ref(false)

async function loadTemplateOptions(): Promise<void> {
  if (!templateKind.value) {
    return
  }
  templateLoading.value = true
  try {
    const result = await templateApi.options(templateKind.value)
    templateOptions.value = result.list
    if (!result.list.length) {
      ElMessage.warning('还没有该类型的测试文档模板，请先到「设置 → 测试文档模板」新增')
      useTemplate.value = false
      templateId.value = null
      return
    }
    const stillExists = result.list.some((item) => item.id === templateId.value)
    if (!stillExists) {
      const preferred = result.list.find((item) => item.isDefault) ?? result.list[0]
      templateId.value = preferred.id
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载产出物模板失败')
  } finally {
    templateLoading.value = false
  }
}

function onTemplateToggle(value: string | number | boolean): void {
  if (value) {
    void loadTemplateOptions()
  } else {
    templateId.value = null
  }
}

/* ---- Excel 导出 ---- */

interface ExcelArtifact {
  blob: Blob
  filename: string
  count: number | null
}

/** 本次执行生成的 Excel 产出；执行成功后自动生成，产出面板里直接可下载。 */
const excelArtifact = ref<ExcelArtifact | null>(null)
const exportingExcel = ref(false)

async function buildExcelArtifact(quiet: boolean, text?: string): Promise<ExcelArtifact | null> {
  const source = text ?? output.value
  if (!excelCapable.value || !source.trim()) {
    return null
  }
  exportingExcel.value = true
  try {
    const result = await labApi.exportOutput({
      capability: capability.value,
      output: source,
      templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
    })
    return {
      blob: result.blob,
      filename: result.filename || `${capability.value}.xlsx`,
      count: result.count,
    }
  } catch (err) {
    if (!quiet) {
      ElMessage.error(err instanceof Error ? err.message : '导出失败')
    }
    return null
  } finally {
    exportingExcel.value = false
  }
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  // 文件名兜底：后端没回传文件名时给个默认名，避免浏览器用一串 GUID 命名、
  // 且文件没有扩展名导致双击打不开。
  link.download = filename || '导出文件'
  link.click()
  URL.revokeObjectURL(url)
}

/** 手动导出：生成（或复用）Excel 后立即下载。 */
async function exportExcel(): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  const artifact = await buildExcelArtifact(false)
  if (!artifact) {
    return
  }
  excelArtifact.value = artifact
  saveBlob(artifact.blob, artifact.filename)
  ElMessage.success('已导出 Excel')
}

/** 执行成功后静默生成 Excel 产出，成品直接挂在产出面板上。 */
async function prepareExcelArtifact(): Promise<void> {
  if (!excelCapable.value) {
    return
  }
  excelArtifact.value = await buildExcelArtifact(true)
}

const exportingWord = ref(false)

/** Word 产出：按需生成并立即下载。text 可传历史产出的原文。 */
async function exportWord(text?: string): Promise<void> {
  const source = text ?? output.value
  if (!source.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  exportingWord.value = true
  try {
    const result = await labApi.exportOutput({
      capability: capability.value,
      output: source,
      templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
      format: 'docx',
    })
    saveBlob(result.blob, result.filename || `${capability.value}.docx`)
    ElMessage.success('已导出 Word')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingWord.value = false
  }
}

const exportingXmind = ref(false)

/** 测试点大纲导出成 .xmind：把解析好的测试点树回传后端生成文件。 */
async function exportXmind(): Promise<void> {
  if (!mindNodes.value.length) {
    ElMessage.warning('暂无测试点可导出')
    return
  }
  exportingXmind.value = true
  try {
    const nodes = toXmindNodes(mindNodes.value)
    const title = (spec.value?.label || capability.value || '测试点脑图').trim() || '测试点脑图'
    const result = await labApi.exportXmind({ title, nodes })
    saveBlob(result.blob, result.filename || `${title}.xmind`)
    ElMessage.success('已导出 Xmind')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingXmind.value = false
  }
}

/** 把 MindNode 树转成后端 xmind_writer 认的 {title, children[]} 结构。 */
function toXmindNodes(nodes: MindNode[]): Array<Record<string, unknown>> {
  return nodes.map((node) => ({
    title: node.title,
    children: toXmindNodes(node.children ?? []),
  }))
}

function downloadExcelArtifact(): void {
  const artifact = excelArtifact.value
  if (artifact) {
    saveBlob(artifact.blob, artifact.filename)
  }
}

/* ---- 一键添加到资产 ---- */

type AssetTarget = 'requirement' | 'bug' | 'regression' | 'sql'

const ASSET_LABEL: Record<AssetTarget, string> = {
  requirement: '需求',
  bug: '缺陷',
  regression: '回归清单',
  sql: 'SQL 分析',
}

/** 后端采纳目标 →「已采纳：xxx」摘要；sql 在 lab.py 里会落库成 sql_analysis。 */
const ADOPTED_TARGET_SUMMARY: Record<string, string> = {
  requirement: '需求',
  bug: '缺陷',
  regression: '回归清单',
  sql_analysis: 'SQL 分析',
  case: '用例',
  report: '报告草稿',
  sql_script: '数据库脚本',
  automation_script: '自动化脚本',
  knowledge: '知识库待审草稿',
}

function adoptedSummaryOf(target: string, payload?: Record<string, unknown>): string {
  if (target === 'case') {
    const count = Number(payload?.count ?? 0)
    return count > 0 ? `用例 × ${count}` : '用例'
  }
  return ADOPTED_TARGET_SUMMARY[target] ?? ''
}

const adoptAssetVisible = ref(false)
const adoptAssetTarget = ref<AssetTarget>('requirement')
const adoptingAsset = ref(false)
const adoptAssetForm = reactive({
  projectId: null as number | null,
  versionId: null as number | null,
  title: '',
})
/** 采纳弹窗内版本下拉跟随弹窗中选的项目。 */
const adoptVersionOptions = ref<Array<{ label: string; value: number }>>([])
const adoptVersionProjectId = ref<number | null>(null)
/** 左侧选定的版本，作为弹窗里版本的默认值。 */
const adoptVersionDefault = ref<number | null>(null)

watch(() => adoptAssetForm.projectId, async (pid) => {
  adoptAssetForm.versionId = null
  if (!pid) {
    adoptVersionOptions.value = []
    adoptVersionProjectId.value = null
    return
  }
  adoptVersionProjectId.value = pid
  try {
    const result = await projectVersionApi.list(pid)
    if (adoptVersionProjectId.value === pid) {
      adoptVersionOptions.value = result.list.map((v) => ({
        label: v.versionCode,
        value: v.id as number,
      }))
      if (adoptVersionOptions.value.some((v) => v.value === adoptVersionDefault.value)) {
        adoptAssetForm.versionId = adoptVersionDefault.value
      }
    }
  } catch {
    adoptVersionOptions.value = []
  }
})

/** 默认标题取产出第一行有效内容，去掉 Markdown 标题符号。 */
function defaultAssetTitle(): string {
  const first = output.value
    .split('\n')
    .map((line) => line.trim().replace(/^#+\s*/, ''))
    .find((line) => Boolean(line))
  return (first || spec.value?.label || capability.value).slice(0, 60)
}

function openAdoptAsset(target: AssetTarget): void {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  adoptAssetTarget.value = target
  adoptVersionDefault.value = versionId.value
  adoptAssetForm.projectId = appStore.currentProjectId
  adoptAssetForm.versionId = versionId.value
  adoptAssetForm.title = defaultAssetTitle()
  adoptAssetVisible.value = true
}

async function confirmAdoptAsset(): Promise<void> {
  if (!adoptAssetForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!adoptAssetForm.title.trim()) {
    ElMessage.warning('请填写标题')
    return
  }
  adoptingAsset.value = true
  try {
    const result = await labApi.adoptOutput({
      capability: capability.value,
      output: output.value,
      target: adoptAssetTarget.value,
      projectId: adoptAssetForm.projectId,
      title: adoptAssetForm.title.trim(),
      moduleId: moduleId.value ?? undefined,
      versionId: adoptAssetForm.versionId ?? undefined,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success(`已添加到${ASSET_LABEL[adoptAssetTarget.value]}：${result.title}`)
    // 后端把 sql 落库成 sql_analysis，按钮禁用判断也用这个 key
    const adoptedKey = adoptAssetTarget.value === 'sql' ? 'sql_analysis' : adoptAssetTarget.value
    markAdopted(adoptedKey, ASSET_LABEL[adoptAssetTarget.value])
    adoptAssetVisible.value = false
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '添加失败')
  } finally {
    adoptingAsset.value = false
  }
}

/* ---- 历史产出 ---- */

/** 右侧面板的两个页签：本次执行结果 / 该能力的历史执行记录。 */
const outputTab = ref<'current' | 'history'>('current')
const HISTORY_PAGE_SIZE = 10

const history = ref<AiRecord[]>([])
const historyTotal = ref(0)
const historyPage = ref(1)
const historyLoading = ref(false)
const historyDetail = ref<AiRecord | null>(null)
/** 历史产出默认只看当前项目；用户显式勾选才跨项目回看。 */
const historyAllProjects = ref(false)

/* ---- 两轮差异对照 ---- */
/** 对比模式：开启后点历史项是勾选（最多 2 条），而不是打开详情。 */
const compareMode = ref(false)
/** 勾选的历史记录 id，最多 2 条，按勾选顺序（先旧后新）。 */
const compareIds = ref<number[]>([])
const compareVisible = ref(false)
const compareLoading = ref(false)
/** 对比结果：新增 / 删除 / 修改。 */
const compareDiff = ref<{ added: string[]; removed: string[]; modified: Array<{ before: string; after: string }> } | null>(null)

/** 本次还没产出时，引导用户去看已有的历史记录。 */
const emptyDescription = computed(() =>
  cancelled.value
    ? '本次执行已取消，可重新执行'
    : historyTotal.value > 0
      ? `尚无产出，可切换到「历史产出」查看 ${historyTotal.value} 条记录`
      : '尚无产出',
)

const historyIsJson = computed(() => {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    return false
  }
  try {
    JSON.parse(text)
    return true
  } catch {
    return false
  }
})

const prettyHistoryJson = computed(() => {
  try {
    return JSON.stringify(JSON.parse(historyDetail.value?.outputText ?? ''), null, 2)
  } catch {
    return historyDetail.value?.outputText ?? ''
  }
})

/** 历史产出默认按当前项目过滤；勾「全部项目」才跨项目回看。 */
async function loadHistory(page = 1): Promise<void> {
  historyLoading.value = true
  try {
    const result = await recordApi.list({
      capability: capability.value,
      // 默认跟随当前项目：历史产出按项目过滤才是用户视角的「我的产出」；
      // 显式勾「全部项目」或没选项目时才放开项目边界
      ...(historyAllProjects.value || !appStore.currentProjectId
        ? {}
        : { projectId: appStore.currentProjectId }),
      pageNum: page,
      pageSize: HISTORY_PAGE_SIZE,
    })
    history.value = result.list
    historyTotal.value = result.total
    historyPage.value = page
    if (historyDetail.value && !result.list.some((item) => item.id === historyDetail.value?.id)) {
      historyDetail.value = null
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载历史产出失败')
  } finally {
    historyLoading.value = false
  }
}

/**
 * 生成完成后的历史刷新：用户在第 1 页就原地刷最新列表；
 * 翻在更后面的页时只同步总数，不拽走列表页码，也不清空正在看的详情。
 */
async function loadHistoryQuietly(): Promise<void> {
  if (historyPage.value <= 1) {
    await loadHistory(1)
    return
  }
  try {
    const result = await recordApi.list({
      capability: capability.value,
      pageNum: 1,
      pageSize: 1,
    })
    historyTotal.value = result.total
  } catch {
    // 静默失败：总数刷新不打扰用户
  }
}

async function openHistory(item: AiRecord): Promise<void> {
  const mySeq = ++historySeq
  try {
    const detail = await recordApi.get(Number(item.id))
    // 请求期间用户又点了另一条：慢响应直接丢弃，不覆盖后点的那条
    if (mySeq === historySeq) {
      historyDetail.value = detail
    }
  } catch (err) {
    if (mySeq === historySeq) {
      ElMessage.error(err instanceof Error ? err.message : '加载历史产出详情失败')
    }
  }
}

/** 切换对比模式：退出时清空勾选与上一次对比结果。 */
function toggleCompareMode(): void {
  compareMode.value = !compareMode.value
  compareIds.value = []
  compareDiff.value = null
}

/** 对比模式下点历史项是勾选/取消，最多 2 条，按勾选顺序先旧后新。 */
function toggleCompare(item: AiRecord): void {
  const id = Number(item.id)
  const index = compareIds.value.indexOf(id)
  if (index >= 0) {
    compareIds.value = compareIds.value.filter((value) => value !== id)
    return
  }
  if (compareIds.value.length >= 2) {
    ElMessage.warning('最多对比两条记录，请先取消一条')
    return
  }
  compareIds.value = [...compareIds.value, id]
}

/** 用例条目摘要：title + 优先级 + 步骤数 + 预期结果片段，用于同标题条目的内容比对。 */
function caseDigest(item: Record<string, unknown>): string {
  const title = String(item.title ?? '').trim()
  const priority = String(item.priority ?? '')
  const steps = Array.isArray(item.steps) ? item.steps.length : 0
  const expected = String(item.expectedResult ?? item.verifyTarget ?? '').slice(0, 40)
  return `${title}｜P=${priority}｜${steps} 步｜${expected}`
}

/** 结构化用例数组的两两 diff：按 title 认亲，新增 / 删除 / 修改。 */
function diffCases(
  before: Record<string, unknown>[],
  after: Record<string, unknown>[],
): { added: string[]; removed: string[]; modified: Array<{ before: string; after: string }> } {
  const beforeMap = new Map(before.map((item) => [String(item.title ?? '').trim(), item]))
  const afterMap = new Map(after.map((item) => [String(item.title ?? '').trim(), item]))
  const added: string[] = []
  const removed: string[] = []
  const modified: Array<{ before: string; after: string }> = []
  for (const title of afterMap.keys()) {
    if (!beforeMap.has(title)) {
      added.push(title)
    }
  }
  for (const [title, item] of beforeMap) {
    const counterpart = afterMap.get(title)
    if (!counterpart) {
      removed.push(title)
    } else if (caseDigest(item) !== caseDigest(counterpart)) {
      modified.push({ before: caseDigest(item), after: caseDigest(counterpart) })
    }
  }
  return { added, removed, modified }
}

/** 非结构化产出的文本行 diff：只区分新增 / 删除行。 */
function diffLines(
  before: string,
  after: string,
): { added: string[]; removed: string[]; modified: Array<{ before: string; after: string }> } {
  const beforeLines = new Set(before.split('\n').map((line) => line.trim()).filter(Boolean))
  const afterLines = new Set(after.split('\n').map((line) => line.trim()).filter(Boolean))
  return {
    added: [...afterLines].filter((line) => !beforeLines.has(line)),
    removed: [...beforeLines].filter((line) => !afterLines.has(line)),
    modified: [],
  }
}

/** 拉两条记录全文，能解析成用例数组就按标题 diff，否则按文本行 diff。 */
async function openCompare(): Promise<void> {
  if (compareIds.value.length !== 2) {
    return
  }
  compareVisible.value = true
  compareLoading.value = true
  compareDiff.value = null
  try {
    const [before, after] = await Promise.all([
      recordApi.get(compareIds.value[0]),
      recordApi.get(compareIds.value[1]),
    ])
    const beforeCases = parseCaseArray(before.outputText ?? '')
    const afterCases = parseCaseArray(after.outputText ?? '')
    compareDiff.value = beforeCases.length || afterCases.length
      ? diffCases(beforeCases, afterCases)
      : diffLines(before.outputText ?? '', after.outputText ?? '')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '对比失败')
  } finally {
    compareLoading.value = false
  }
}

function copyHistory(): void {
  const text = historyDetail.value?.outputText ?? ''
  if (!text) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  void copyTextToClipboard(text).then((ok) => {
    if (ok) {
      ElMessage.success('已复制到剪贴板')
    } else {
      ElMessage.error('复制失败，请手动选择文本复制')
    }
  })
}

function downloadHistory(): void {
  const text = historyDetail.value?.outputText ?? ''
  if (!text) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  downloadText(text, `${capability.value}-${localStampOf(historyDetail.value?.createdAt) || 'history'}.md`)
}

/** 历史产出导出 Excel。 */
async function exportHistoryExcel(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  const artifact = await buildExcelArtifact(false, text)
  if (artifact) {
    saveBlob(artifact.blob, artifact.filename)
    ElMessage.success('已导出 Excel')
  }
}

/** 历史产出导出 Word。 */
async function exportHistoryWord(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  await exportWord(text)
}

/** 历史产出导出 Xmind（仅测试点能力）。 */
async function exportHistoryXmind(): Promise<void> {
  const text = historyDetail.value?.outputText ?? ''
  if (!text.trim()) {
    ElMessage.warning('这条记录没有保存产出原文')
    return
  }
  try {
    const nodes = testpointToMindNodes(JSON.parse(text))
    if (!nodes.length) {
      ElMessage.warning('历史产出里没有解析到测试点')
      return
    }
    exportingXmind.value = true
    const xmindData = toXmindNodes(nodes)
    const title = (spec.value?.label || capability.value || '测试点脑图').trim() || '测试点脑图'
    const result = await labApi.exportXmind({ title, nodes: xmindData })
    saveBlob(result.blob, result.filename || `${title}.xmind`)
    ElMessage.success('已导出 Xmind')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '导出失败')
  } finally {
    exportingXmind.value = false
  }
}

/** 历史产出解析出的测试点树（供导出 Xmind 用）。 */
const historyMindNodes = computed<MindNode[]>(() => {
  if (capability.value !== 'testpoint_generation' || !historyDetail.value?.outputText) {
    return []
  }
  try {
    return testpointToMindNodes(JSON.parse(historyDetail.value.outputText))
  } catch {
    return []
  }
})

function reviewText(row: AiRecord): string {
  if (row.reviewStatus === 'approved') return '已采纳'
  if (row.reviewStatus === 'rejected') return '已驳回'
  return row.reviewRequired ? '待复核' : '无需复核'
}

function reviewTagType(row: AiRecord): 'success' | 'danger' | 'warning' | 'info' {
  if (row.reviewStatus === 'approved') return 'success'
  if (row.reviewStatus === 'rejected') return 'danger'
  return row.reviewRequired ? 'warning' : 'info'
}

watch(outputTab, (tab) => {
  // 每次切到历史页签都重新拉一次：别的会话/顺序执行也会往同一能力写记录
  if (tab === 'history') {
    void loadHistory(historyPage.value)
  }
})

/** 产出展示格式：JSON 能力默认看结构化 JSON，Markdown 能力默认看渲染视图。 */
const outputViewFormat = ref<'markdown' | 'json'>('markdown')

/** 当前能力是否为 JSON 产出能力：据 spec.outputFormat 判型。 */
const isJsonCapability = computed(() => spec.value?.outputFormat === 'json')

/** 换能力 / 载入流水线记录时按能力重置视图格式，避免 JSON 能力停在 markdown 页签（反之亦然）。 */
function resetOutputViewFormat(): void {
  outputViewFormat.value = isJsonCapability.value ? 'json' : 'markdown'
}

/**
 * 可选变量以提示词模板的 optional 声明为准（后端会填「（未提供）」占位），
 * 所以表单不再强制填写，避免提示词里明明写了可选还卡住用户。
 */
function isOptionalVariable(name: string): boolean {
  return (spec.value?.optionalVariables ?? []).includes(name)
}

const prettyJson = computed(() => {
  try {
    return JSON.stringify(JSON.parse(output.value), null, 2)
  } catch {
    return output.value
  }
})

/** JSON 视图下产出解析失败：不再静默回落，顶部给「结构化解析失败」徽标让用户能区分。 */
const jsonParseFailed = computed(() => {
  if (!output.value || outputViewFormat.value !== 'json') {
    return false
  }
  try {
    JSON.parse(output.value)
    return false
  } catch {
    return true
  }
})

/** 脑图数据：测试点能力取模型 JSON，xmind 能力取解析出来的树。 */
const mindTree = computed<MindNode[]>(() => {
  if (capability.value === 'xmind_to_case') {
    return xmindTree.value
  }
  if (!spec.value?.mindmap || !output.value) {
    return []
  }
  try {
    return testpointToMindNodes(JSON.parse(output.value))
  } catch {
    return []
  }
})
const mindNodes = computed<MindNode[]>(() => mindTree.value)

/** 分类清单来自 store：内置中文分类 + 自定义分类。 */
const categoryOptions = computed(() => categoryStore.options)

/** 可导入的文档格式。 */
const DOC_ACCEPT = '.docx,.doc,.xlsx,.xlsm,.csv,.md,.markdown,.txt,.log,.json,.html,.htm,.pdf'

/** 可贴入的图片格式：只列本机确实能解码的格式。 */
const IMAGE_ACCEPT =
  '.jpg,.jpeg,.png,.apng,.gif,.svg,.webp,.bmp,.tif,.tiff,.psd,.heif,.heic,.avif'

const importing = ref(false)
const uploadingImage = ref(false)
/** 已导入的文档（文本已并入输入框，这里只留个名单）。 */
const documents = ref<DocumentAttachment[]>([])
/** 已去水印的图片，随执行请求一起发给模型。 */
const images = ref<ImageAttachment[]>([])

async function uploadDocumentFile(options: UploadRequestOptions): Promise<void> {
  importing.value = true
  try {
    const form = new FormData()
    form.append('file', options.file)
    const result = await labApi.uploadDocument(form)
    documents.value = [...documents.value, result]
    const target = primaryField.value
    if (target) {
      const current = values[target] ?? ''
      values[target] = current ? `${current}\n\n${result.text}` : result.text
    }
    if (result.truncated) {
      ElMessage.warning(`文档过长，已截取前 ${result.chars} 字`)
    } else {
      ElMessage.success(`已导入《${result.fileName}》${result.chars} 字`)
    }
    if (result.note) {
      ElMessage.info(result.note)
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '文档导入失败')
  } finally {
    importing.value = false
  }
}

async function uploadImageFile(options: UploadRequestOptions): Promise<void> {
  uploadingImage.value = true
  try {
    const form = new FormData()
    form.append('file', options.file)
    const result = await labApi.uploadImage(form)
    images.value = [...images.value, result]
    ElMessage.success(result.watermarkApplied ? '图片已去水印' : result.note || '图片已处理')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '图片处理失败')
  } finally {
    uploadingImage.value = false
  }
}

/** 粘贴图片：从剪贴板里取第一张图片，先去水印再贴入。 */
async function onPaste(event: ClipboardEvent): Promise<void> {
  const items = event.clipboardData?.items
  if (!items) {
    return
  }
  for (const item of Array.from(items)) {
    if (item.kind !== 'file' || !item.type.startsWith('image/')) {
      continue
    }
    const file = item.getAsFile()
    if (!file) {
      continue
    }
    event.preventDefault()
    uploadingImage.value = true
    try {
      const dataUrl = await readAsDataUrl(file)
      const result = await labApi.uploadImageDataUrl(dataUrl)
      images.value = [...images.value, result]
      ElMessage.success(result.watermarkApplied ? '图片已去水印' : result.note || '图片已处理')
    } catch (err) {
      ElMessage.error(err instanceof Error ? err.message : '粘贴图片失败')
    } finally {
      uploadingImage.value = false
    }
    return
  }
}

function readAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('读取剪贴板图片失败'))
    reader.readAsDataURL(file)
  })
}

async function removeImage(attachmentId: string): Promise<void> {
  images.value = images.value.filter((item) => item.attachmentId !== attachmentId)
  try {
    await labApi.deleteAttachment(attachmentId)
  } catch {
    // 附件删不掉不影响本次执行，忽略即可
  }
}

function resetValues(): void {
  Object.keys(values).forEach((key) => delete values[key])
  Object.keys(multiValues).forEach((key) => delete multiValues[key])
  const allFields = CAPABILITY_FORMS[capability.value] ?? []
  allFields.forEach((field) => {
    values[field.name] = field.defaultValue ?? ''
    if (field.type === 'multiselect') {
      multiValues[field.name] = (field.defaultValue ?? '')
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean)
    }
  })
  // 目标类型与框架联动：默认框架若不适用于当前目标类型，落到第一个可用项
  syncFrameworkOptions()
  // 原文不在 URL 里：新链接只带短 token，旧链接仍是 ?text=，两种都还原
  const preset = resolveRequirementText(route.query)
  if (preset && primaryField.value) {
    values[primaryField.value] = preset
  }
  const moduleQuery = Number(route.query.moduleId ?? 0)
  moduleId.value = moduleQuery > 0 ? moduleQuery : null
  const mode = route.query.mode
  dataMode.value = mode === 'files' ? 'files' : mode === 'samples' ? 'samples'
    : mode === 'pool' ? 'pool' : 'sql'
  if (moduleId.value) {
    labStore.currentModuleId = moduleId.value
  }
  syncModulePath()
}

/** 项目名称：下拉列出已有项目，同时允许直接输入新名称。 */
function projectSuggestions(query: string, cb: (items: Array<{ value: string }>) => void): void {
  const keyword = query.trim().toLowerCase()
  cb(
    appStore.projects
      .filter((item) => !keyword || item.name.toLowerCase().includes(keyword))
      .map((item) => ({ value: item.name })),
  )
}

/** 框架候选项随目标类型联动，当前选中的框架不再可选时自动换成第一个可用项。 */
function syncFrameworkOptions(): void {
  const frameworkField = (CAPABILITY_FORMS[capability.value] ?? []).find(
    (field) => field.name === 'framework',
  )
  if (!frameworkField) {
    return
  }
  const allowed = visibleOptions(frameworkField, formContext.value).map((item) => item.value)
  if (!allowed.length) {
    return
  }
  const current = values.framework ?? ''
  if (!allowed.includes(current)) {
    values.framework = allowed[0]
  }
}

/**
 * 选了功能点后，把功能点路径带进「可能归属的模块」这类字段，
 * 免得用户再手抄一遍路径。
 */
function syncModulePath(): void {
  if (!fields.value.some((field) => field.name === 'modulePath')) {
    return
  }
  const path = moduleOptions.value.find((item) => item.id === moduleId.value)?.path ?? ''
  if (path) {
    values.modulePath = path
  }
}

async function uploadXmind(options: UploadRequestOptions): Promise<void> {
  const form = new FormData()
  form.append('file', options.file)
  parsing.value = true
  try {
    const result = await labApi.parseXmind(form)
    xmindTree.value = result.tree
    values.xmindOutline = result.outlineText
    ElMessage.success('已解析 .xmind 大纲')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '解析失败')
  } finally {
    parsing.value = false
  }
}

async function parseOutlineText(): Promise<void> {
  const text = values.xmindOutline ?? ''
  if (!text.trim()) {
    ElMessage.warning('请先粘贴大纲文本')
    return
  }
  parsing.value = true
  try {
    const result = await labApi.parseOutline(text)
    xmindTree.value = result.tree
    ElMessage.success('已解析大纲')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '解析失败')
  } finally {
    parsing.value = false
  }
}

function onDegrade(info: DegradeInfo): void {
  ElMessage({ type: 'warning', message: info.message, duration: 3000, showClose: false })
}

/* ---- 外发前的站内脱敏检查 ---- */

const maskPreviewVisible = ref(false)
const maskPreviewLoading = ref(false)
const maskPreview = ref<MaskInfo | null>(null)
let maskPreviewResolve: (() => void) | null = null

/**
 * 打开脱敏预览；返回的 Promise 在窗口关闭后 resolve，
 * 让外发确认框回到「已确认数据脱敏 / 先检查」的二选一。
 */
async function openMaskPreview(): Promise<void> {
  // 先挂上关闭回调再发请求：用户可能在请求返回前就关掉窗口
  const closed = new Promise<void>((resolve) => {
    maskPreviewResolve = resolve
  })
  maskPreviewVisible.value = true
  maskPreviewLoading.value = true
  maskPreview.value = null
  try {
    maskPreview.value = await aiApi.maskPreview(JSON.stringify(buildVariables(), null, 2))
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '脱敏检查失败')
  } finally {
    maskPreviewLoading.value = false
  }
  await closed
}

function finishMaskPreview(): void {
  maskPreviewResolve?.()
  maskPreviewResolve = null
}

/** 后端校验失败会带英文变量名与提示词编码，展示前换成中文。 */
function localizedError(message: string): string {
  let text = message
  ;(CAPABILITY_FORMS[capability.value] ?? []).forEach((field) => {
    text = text.split(field.name).join(field.label)
  })
  return text.replace(/^提示词\s+\S+\s+缺少变量：/, '缺少必填输入：')
}

async function run(): Promise<void> {
  const missing = fields.value
    .filter((field) => {
      if (field.type === 'multiselect') {
        return !(multiValues[field.name]?.length ?? 0) && !isOptionalVariable(field.name)
      }
      return !values[field.name]?.trim() && !isOptionalVariable(field.name)
    })
    .map((field) => field.label)
  if (missing.length) {
    ElMessage.warning(`请填写：${missing.join('、')}`)
    return
  }
  // 云端模型会把输入发到第三方，执行前先让人确认数据已脱敏
  if (!(await aiGuard.ensureExternalConfirmed({ onInspect: openMaskPreview }))) {
    return
  }
  running.value = true
  cancelled.value = false
  stopping.value = false
  activeTaskId = null
  const mySeq = ++runSeq
  const controller = new AbortController()
  streamAbort = controller
  output.value = ''
  loadedRecordId.value = null
  excelArtifact.value = null
  finished.value = false
  reasoning.value = ''
  model.value = ''
  latencyMs.value = 0
  refs.value = []
  reviewRequired.value = false
  reviewUnknown.value = false
  truncated.value = false
  rejected.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  maskInfo.value = null
  dedupInfo.value = null
  const startedAt = Date.now()
  try {
    await streamPost(
      `/lab/${capability.value}/stream`,
      {
        variables: buildVariables(),
        // 去重比对域跟着当前项目：不传就只剩功能点，没选功能点时库里一条也比对不上
        projectId: appStore.currentProjectId ?? undefined,
        moduleId: moduleId.value ?? undefined,
        attachmentIds: images.value.map((item) => item.attachmentId),
        templateId: useTemplate.value && templateId.value ? templateId.value : undefined,
      },
      {
        onStart: (frame) => {
          if (mySeq !== runSeq) return
          activeTaskId = frame.taskId == null ? null : Number(frame.taskId)
          egressWarning.value = String(frame.egressWarning ?? '')
          const list = frame.refs
          if (Array.isArray(list)) {
            refs.value = list as KnowledgeRef[]
          }
        },
        onDelta: (content) => {
          if (mySeq !== runSeq) return
          output.value += content
        },
        onReasoning: (content) => {
          if (mySeq !== runSeq) return
          reasoning.value += content
        },
        onUsage: (usage) => {
          if (mySeq !== runSeq) return
          const name = usage.model ?? usage.modelName
          if (typeof name === 'string' && name) {
            model.value = name
          }
        },
        onDegrade,
        onMask: (info) => {
          if (mySeq !== runSeq) return
          maskInfo.value = info
        },
        onDone: (text, frame) => {
          if (mySeq !== runSeq) return
          if (text) {
            output.value = text
          }
          if (frame.mask && typeof frame.mask === 'object') {
            maskInfo.value = frame.mask as MaskInfo
          }
          finished.value = true
          reviewRequired.value = frame.reviewRequired === true
          reviewUnknown.value = frame.reviewUnknown === true
          truncated.value = frame.truncated === true
          // done 帧带回落库记录号：采纳走 recordId 幂等键就靠它
          if (frame.recordId != null) {
            loadedRecordId.value = Number(frame.recordId)
          }
          dedupInfo.value = readDedupConclusion(frame.dedup)
          latencyMs.value = Date.now() - startedAt
          // 用例类能力同步生成 Excel 产出，产出面板里直接可下载
          void prepareExcelArtifact()
          // 本次执行已经入库：只刷第 1 页；用户正翻在后面时不拽走列表与正在看的详情
          void loadHistoryQuietly()
        },
        onError: (message) => {
          if (mySeq !== runSeq) return
          // 用户自己点停止时流会以「用户取消」收尾，这是预期结果，不该再弹红色错误
          if (!cancelled.value) {
            ElMessage.error(localizedError(message))
          }
        },
      },
      controller.signal,
    )
  } finally {
    running.value = false
    stopping.value = false
    streamAbort = null
    latencyMs.value = latencyMs.value || Date.now() - startedAt
  }
}

/** 停止执行：先通知后端把任务落成已取消，再断开流，避免模型继续产出。 */
async function stop(): Promise<void> {
  if (!running.value || stopping.value) {
    return
  }
  stopping.value = true
  cancelled.value = true
  const taskId = activeTaskId
  streamAbort?.abort()
  if (taskId) {
    try {
      await labApi.cancelTask(taskId)
    } catch {
      // 流已断开时后端也会把任务判为已取消，这里不再打断用户
    }
  }
  ElMessage.info('已取消本次执行')
}

/**
 * 拼装提交给后端的变量：下拉与多选统一转成可读文本，
 * 多选用「、」连接，避免模型把数组序号当成步骤。
 */
function buildVariables(): Record<string, string> {
  const payload: Record<string, string> = {}
  fields.value.forEach((field) => {
    if (field.type === 'multiselect') {
      const picked = multiValues[field.name] ?? []
      payload[field.name] = picked.map((item) => optionPromptText(field, item)).join('、')
      return
    }
    const raw = values[field.name] ?? ''
    payload[field.name] = field.type === 'select' && raw ? optionPromptText(field, raw) : raw
  })
  return payload
}

/**
 * 复制到剪贴板：优先 navigator.clipboard；非安全上下文（http://局域网 IP）下
 * navigator.clipboard 为 undefined，用 textarea + execCommand('copy') 兜底。
 * 返回是否成功，由调用方给 toast，失败不静默。
 */
async function copyTextToClipboard(text: string): Promise<boolean> {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 落到下面的 execCommand 兜底
    }
  }
  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.select()
    const ok = document.execCommand('copy')
    document.body.removeChild(textarea)
    return ok
  } catch {
    return false
  }
}

/** 本地时间 `YYYYMMDD-HHMM`：下载文件名不再用 UTC 日期（否则比页面晚 8 小时）。 */
function localStampOf(iso?: string): string {
  const date = iso ? new Date(iso) : new Date()
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}`
}

function copyOutput(): void {
  if (!output.value) {
    ElMessage.warning('暂无产出')
    return
  }
  void copyTextToClipboard(output.value).then((ok) => {
    if (ok) {
      ElMessage.success('已复制到剪贴板')
    } else {
      ElMessage.error('复制失败，请手动选择文本复制')
    }
  })
}

function download(): void {
  if (!output.value) {
    ElMessage.warning('暂无产出')
    return
  }
  const label = spec.value?.label ?? capability.value
  downloadText(output.value, `${label}-${localStampOf()}.md`)
}

function downloadText(text: string, filename: string): void {
  // .md/.csv 前置 BOM，Excel 打开 UTF-8 中文不乱码
  const content = /\.(md|markdown|csv|txt)$/i.test(filename) ? `\ufeff${text}` : text
  const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  // 文件名兜底：保证下载的文件始终带 .md 扩展名
  link.download = filename || `产出-${localStampOf()}.md`
  link.click()
  URL.revokeObjectURL(url)
}

const knowledgeVisible = ref(false)
const savingKnowledge = ref(false)
const knowledgeForm = reactive({ projectId: null as number | null, title: '', category: DEFAULT_KNOWLEDGE_CATEGORY, tags: '' })

function saveToKnowledge(): void {
  // 首次入池必须让用户确认项目归属（默认当前项目，可改）
  knowledgeForm.projectId = appStore.currentProjectId
  knowledgeForm.title = `${spec.value?.label ?? capability.value} ${new Date().toLocaleString('zh-CN')}`
  knowledgeForm.category = DEFAULT_KNOWLEDGE_CATEGORY
  knowledgeForm.tags = ''
  knowledgeVisible.value = true
}

async function confirmSaveKnowledge(): Promise<void> {
  if (!knowledgeForm.projectId) {
    ElMessage.warning('请选择项目')
    return
  }
  if (!knowledgeForm.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  savingKnowledge.value = true
  try {
    await knowledgeApi.createDraft({
      title: knowledgeForm.title,
      content: output.value,
      summary: output.value.slice(0, 200),
      category: knowledgeForm.category,
      tags: knowledgeForm.tags,
      moduleId: moduleId.value,
      projectId: knowledgeForm.projectId ?? undefined,
      sourceType: 'ai_output',
      producer: capability.value,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success('已进入待审核池，审核通过后才计入数字资产')
    markAdopted('knowledge', '知识库待审草稿')
    knowledgeVisible.value = false
    // 知识库待审数是实时分区，入池后要重算角标
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '保存失败')
  } finally {
    savingKnowledge.value = false
  }
}

/**
 * 标记某类资产已采纳：产出区对应按钮禁用 + 头部摘要文案。
 * 后端 claim_adoption 已按 recordId+target 幂等，这里只做即时的 UI 反馈。
 */
function markAdopted(target: string, summary: string): void {
  if (!adoptedTargets.value.includes(target)) {
    adoptedTargets.value = [...adoptedTargets.value, target]
  }
  if (summary && !adoptedSummaries.value.includes(summary)) {
    adoptedSummaries.value = [...adoptedSummaries.value, summary]
  }
}

function isAdopted(target: string): boolean {
  return adoptedTargets.value.includes(target)
}

/** 是否可驳回：有落库记录号、尚未采纳也未驳回。驳回是终态，与采纳互斥。 */
const canReject = computed(
  () => Boolean(loadedRecordId.value) && finished.value && !rejected.value && !adoptedSummaries.value.length,
)

/** 驳回并留意见：原因必填，写入审计；驳回后该产出进入终态，不可再采纳。 */
async function rejectCurrent(): Promise<void> {
  if (!loadedRecordId.value) {
    return
  }
  let note = ''
  try {
    const { value } = await ElMessageBox.prompt(
      '请填写驳回原因（写清要改什么），驳回后该产出进入终态，不可再采纳。',
      '驳回产出',
      {
        confirmButtonText: '驳回',
        cancelButtonText: '取消',
        inputType: 'textarea',
        inputPlaceholder: '例如：结论缺少数据支撑、用例覆盖不全',
        inputValidator: (text: string) => (text.trim() ? true : '请填写驳回原因'),
      },
    )
    note = value
  } catch {
    return
  }
  try {
    await recordApi.review(loadedRecordId.value, 'rejected', note)
    rejected.value = true
    // 驳回后待复核徽标回落，立即重算
    await badgeStore.load()
    ElMessage.success('已驳回，该产出进入终态')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '驳回失败')
  }
}

/** 中断产出的复制：先确认用户知道内容可能被截断，再落剪贴板。 */
async function copyInterruptedOutput(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '产出可能被截断，复制内容仅供留档核对，请勿直接采纳。',
      '复制不完整产出',
      { type: 'warning', confirmButtonText: '仍要复制', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    const ok = await copyTextToClipboard(output.value)
    if (ok) {
      ElMessage.success('已复制原文')
    } else {
      ElMessage.error('复制失败，请手动选择文本复制')
    }
  } catch {
    ElMessage.error('复制失败，请手动选择文本复制')
  }
}

/** 采纳弹窗里的一行：用例载荷 + 本次判重命中 + 采纳来源（AI 原样 / 改过 / 手工）。 */
interface AdoptRow extends AdoptCaseItem {
  dupHit?: LabDedupHit
  origin?: 'ai' | 'ai_edited' | 'manual'
  /** 条目判定：认可（默认）采纳，有异议过滤不采纳。 */
  decision?: 'ok' | 'disputed'
}

/** done 帧里的 dedup 是未知类型：不是对象就当作本次没做判定。 */
function readDedupConclusion(raw: unknown): LabDedupConclusion | null {
  if (!raw || typeof raw !== 'object') {
    return null
  }
  return raw as LabDedupConclusion
}

const adoptVisible = ref(false)
const adopting = ref(false)
const adoptRows = ref<AdoptRow[]>([])
/** 采纳判定只分「认可 / 有异议」两态：有异议的用例采纳时过滤掉，不落正式资产。 */
const adoptReviewOptions = [
  { value: 'ok', label: '认可' },
  { value: 'disputed', label: '有异议' },
]
/** 当前勾选集：默认不含疑似重复，用户可自行恢复。 */
const adoptSelection = ref<AdoptRow[]>([])
const adoptTable = ref<{
  clearSelection: () => void
  toggleRowSelection: (row: AdoptRow, selected: boolean) => void
} | null>(null)
const requirementOptions = ref<Requirement[]>([])
const adoptModuleOptions = ref<ModuleOption[]>([])
const adoptCaseVersionOptions = ref<Array<{ label: string; value: number }>>([])
const adoptForm = reactive({
  projectId: null as number | null,
  requirementId: null as number | null,
  moduleId: null as number | null,
  versionId: null as number | null,
})

/** 采纳用例弹窗里的需求、功能点、版本都跟随弹窗里选的项目，换项目就重取。 */
async function loadAdoptScope(): Promise<void> {
  const pid = adoptForm.projectId
  adoptForm.requirementId = null
  adoptForm.moduleId = null
  adoptForm.versionId = null
  requirementOptions.value = []
  adoptModuleOptions.value = []
  adoptCaseVersionOptions.value = []
  if (!pid) {
    return
  }
  try {
    const modules = await moduleApi.options(pid, true)
    if (adoptForm.projectId === pid) {
      adoptModuleOptions.value = modules
    }
  } catch {
    adoptModuleOptions.value = []
  }
  try {
    const page = await requirementApi.list({ projectId: pid, pageSize: 100 })
    if (adoptForm.projectId === pid) {
      requirementOptions.value = page.list ?? []
    }
  } catch {
    requirementOptions.value = []
  }
  try {
    const result = await projectVersionApi.list(pid)
    if (adoptForm.projectId === pid) {
      adoptCaseVersionOptions.value = result.list.map((item) => ({
        label: item.versionCode,
        value: item.id as number,
      }))
    }
  } catch {
    adoptCaseVersionOptions.value = []
  }
}

/** 弹窗里换了项目，原来选的需求、功能点、版本都属于上一个项目。 */
function onAdoptProjectChange(): void {
  void loadAdoptScope()
}

/** 只把标量转文本：嵌套对象不 String() 成 `[object Object]`。 */
function stepScalar(value: unknown): string {
  if (typeof value === 'string') {
    return value
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  return ''
}

/** 优先级徽标色：P0 红、P1 黄、P2 灰，其余默认。 */
function priorityTag(priority: string): 'danger' | 'warning' | 'info' | 'primary' {
  if (priority === 'P0') return 'danger'
  if (priority === 'P1') return 'warning'
  if (priority === 'P2') return 'info'
  return 'primary'
}

/** 采纳来源徽标：AI 原样 / 已修订 / 手工补充。 */
function adoptOriginMeta(origin?: string): { text: string; type: 'info' | 'warning' | 'success' } {
  if (origin === 'manual') return { text: '手工补', type: 'success' }
  if (origin === 'ai_edited') return { text: '已修订', type: 'warning' }
  return { text: 'AI 原样', type: 'info' }
}

/** 采纳行的来源计数：AI 原样 / 改过 / 手工。 */
const adoptOriginCounts = computed(() => {
  const counts = { ai: 0, aiEdited: 0, manual: 0 }
  for (const row of adoptRows.value) {
    const origin = row.origin ?? 'ai'
    if (origin === 'manual') counts.manual += 1
    else if (origin === 'ai_edited') counts.aiEdited += 1
    else counts.ai += 1
  }
  return counts
})

/** 修订率 = 改过 + 手工 占全部的比例，作为「AI 用例生成深度」的采纳侧证据。 */
const adoptRevisionRate = computed(() => {
  const total = adoptRows.value.length
  if (!total) return 0
  return (adoptOriginCounts.value.aiEdited + adoptOriginCounts.value.manual) / total
})

/** 行内改标题即标记 ai_edited：只有 AI 原样才升级成「已修订」，手工补的不回退。 */
function onAdoptTitleEdit(row: AdoptRow): void {
  if (row.origin !== 'manual') {
    row.origin = 'ai_edited'
  }
}

/** 手工新增一行：来源 manual，默认勾选，改完标题直接可采纳。 */
function addManualRow(): void {
  const row: AdoptRow = {
    title: '',
    caseType: 'functional',
    priority: 'P2',
    steps: [],
    origin: 'manual',
    decision: 'ok',
  }
  adoptRows.value = [...adoptRows.value, row]
  void nextTick().then(() => {
    adoptTable.value?.toggleRowSelection(row, true)
  })
}

/** 把不同能力的 JSON 产出归一成用例草稿结构。 */
function toAdoptItems(raw: unknown): AdoptCaseItem[] {
  if (!Array.isArray(raw)) {
    return []
  }
  const items: AdoptCaseItem[] = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') {
      continue
    }
    const record = entry as Record<string, unknown>
    const title = String(record.title ?? '').trim()
    if (!title) {
      continue
    }
    const rawSteps = record.steps
    const steps = Array.isArray(rawSteps)
      ? rawSteps
          .map((step) => {
            if (typeof step === 'string') {
              return { action: step, expected: '' }
            }
            const item = (step ?? {}) as Record<string, unknown>
            return {
              // 模型给 desc/text/operation 时按同一语义归一，不再静默丢成 0 步骤
              action: stepScalar(item.action ?? item.step ?? item.desc ?? item.text ?? item.operation),
              expected: stepScalar(item.expected ?? item.expectedResult ?? item.verifyTarget),
            }
          })
          .filter((step) => step.action.trim() || step.expected.trim())
      : []
    items.push({
      title,
      caseType: String(record.caseType ?? 'functional'),
      priority: String(record.priority ?? 'P2'),
      preconditions: String(record.preconditions ?? ''),
      steps,
      expectedResult: String(record.expectedResult ?? record.verifyTarget ?? ''),
      tags: String(record.tags ?? record.module ?? ''),
    })
  }
  return items
}

/**
 * 把本次判重命中贴到采纳行上。
 * 不用 hit.index：它对齐的是收尾后的产出数组，而 toAdoptItems 还会再滤掉没标题的条目，
 * 下标到这里已经二次错位。标题是去重的比对主键，同标题的副本一起标——宁可多标，不漏标。
 */
function withDupMarks(rows: AdoptCaseItem[]): AdoptRow[] {
  // 已被增量模式摘走的命中不在产出里，剩下的才需要让人复核
  const hits = (dedupInfo.value?.items ?? []).filter((hit) => hit.dropped !== true)
  const byTitle = new Map<string, LabDedupHit>()
  for (const hit of hits) {
    const key = String(hit.title ?? '').trim()
    if (key && !byTitle.has(key)) {
      byTitle.set(key, hit)
    }
  }
  return rows.map((row) => {
    const hit = byTitle.get(String(row.title ?? '').trim())
    const base = { ...row, decision: (row as AdoptRow).decision ?? ('ok' as const) }
    return hit ? { ...base, dupHit: hit } : base
  })
}

const adoptSuspectRows = computed(() => adoptRows.value.filter((row) => row.dupHit))

/** 疑似重复是否已全部勾回：决定按钮是「恢复」还是「取消勾选」。 */
const adoptSuspectsRestored = computed(
  () =>
    adoptSuspectRows.value.length > 0 &&
    adoptSuspectRows.value.every((row) => adoptSelection.value.includes(row)),
)

/** 按用例类型分组统计，供采纳弹窗「按类型勾选」分维度快捷勾选。 */
const adoptTypeGroups = computed(() => {
  const counts = new Map<string, number>()
  for (const row of adoptRows.value) {
    const type = String(row.caseType ?? 'functional')
    counts.set(type, (counts.get(type) ?? 0) + 1)
  }
  return [...counts.entries()].map(([type, count]) => ({ type, count }))
})

function isTypeAllSelected(type: string): boolean {
  const rows = adoptRows.value.filter((row) => String(row.caseType ?? 'functional') === type)
  return rows.length > 0 && rows.every((row) => adoptSelection.value.includes(row))
}

function isTypePartial(type: string): boolean {
  const rows = adoptRows.value.filter((row) => String(row.caseType ?? 'functional') === type)
  const selected = rows.filter((row) => adoptSelection.value.includes(row)).length
  return selected > 0 && selected < rows.length
}

/** 点类型勾选框：该类型全选或全不选。 */
function toggleType(type: string): void {
  const table = adoptTable.value
  if (!table) {
    return
  }
  const rows = adoptRows.value.filter((row) => String(row.caseType ?? 'functional') === type)
  const allSelected = rows.every((row) => adoptSelection.value.includes(row))
  for (const row of rows) {
    table.toggleRowSelection(row, !allSelected)
  }
}

/** 判定口径与比对基数：让用户知道少勾的这几条是按什么判出来的。 */
const adoptDedupText = computed(() => {
  const info = dedupInfo.value
  if (!info || !(Number(info.hitCount ?? 0) || adoptSuspectRows.value.length)) {
    return ''
  }
  const label = String(info.modeLabel || info.mode || '标记')
  const hits = Number(info.hitCount ?? 0)
  const shown = (info.items ?? []).length
  const base =
    `判定口径「${label}」：比对产出 ${Number(info.compared ?? 0)} 条、` +
    `库内基线 ${Number(info.existingTotal ?? 0)} 条，命中 ${hits} 条`
  return hits > shown ? `${base}，另有 ${hits - shown} 条未逐条列出` : base
})

/** 勾选集默认排除疑似重复。 */
function applyAdoptSelection(): void {
  const table = adoptTable.value
  if (!table) {
    return
  }
  table.clearSelection()
  for (const row of adoptRows.value) {
    table.toggleRowSelection(row, !row.dupHit)
  }
}

/** 表格实例要等弹窗渲染完才拿到，重试几次比赌一个 nextTick 稳。 */
async function applyAdoptSelectionWhenMounted(): Promise<void> {
  for (let tick = 0; tick < 3; tick += 1) {
    await nextTick()
    if (adoptTable.value) {
      applyAdoptSelection()
      return
    }
  }
}

function onAdoptSelectionChange(rows: AdoptRow[]): void {
  adoptSelection.value = rows
}

/** 同一个开关负责恢复与反向取消，只动命中行。 */
function toggleAdoptSuspects(): void {
  const table = adoptTable.value
  if (!table) {
    return
  }
  const pick = !adoptSuspectsRestored.value
  for (const row of adoptSuspectRows.value) {
    table.toggleRowSelection(row, pick)
  }
  ElMessage.success(
    pick ? `已恢复勾选 ${adoptSuspectRows.value.length} 条疑似重复` : '已取消勾选疑似重复',
  )
}

/** 命中来源说人话。 */
function dedupSourceText(source?: string): string {
  if (source === 'batch') return '本批次'
  if (source === 'existing') return '库内'
  return source || '-'
}

/** 0–1 的相似度转百分比文案。 */
function similarityPercent(similarity?: number): string {
  return `${Math.round(Number(similarity ?? 0) * 100)}%`
}

/** 命中依据说人话：撞了谁、像到多少、为什么算重复。 */
function dupHitTip(hit: LabDedupHit): string {
  const target = hit.matchedTitle || hit.matchedRef || '未知用例'
  return `${hit.reason || '标题或步骤高度相似'}｜相似度 ${similarityPercent(hit.similarity)}｜撞于${dedupSourceText(hit.source)}「${target}」`
}

async function openAdopt(): Promise<void> {
  // 与后端导出同一口径：裸数组 / {cases|list|data} 包装 / ```json 围栏都认
  const parsed = parseStructured(output.value)
  adoptRows.value = parsed.ok ? withDupMarks(toAdoptItems(unwrapRecords(parsed.value))) : []
  if (!parsed.ok) {
    ElMessage.warning('产出不是合法 JSON，无法自动采纳；请检查原文里的代码块是否完整')
    return
  }
  if (!adoptRows.value.length) {
    // 解析出 0 条时开弹窗只会得到一张空白表：明确告诉用户去原文里定位问题
    ElMessage.warning('产出里没有解析出可采纳的结构化条目；请检查原文 JSON 是否为 {cases:[…]} 包装或条目数组')
    return
  }
  adoptSelection.value = []
  adoptForm.projectId = appStore.currentProjectId
  await loadAdoptScope()
  if (adoptForm.projectId === appStore.currentProjectId) {
    adoptForm.moduleId = moduleId.value
    adoptForm.versionId = versionId.value
  }
  adoptVisible.value = true
  await applyAdoptSelectionWhenMounted()
}

async function confirmAdopt(): Promise<void> {
  if (!adoptForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!adoptSelection.value.length) {
    ElMessage.warning('请先勾选要采纳的用例')
    return
  }
  // 判定为「有异议」的用例不落正式资产，只采纳「认可」的
  const adoptable = adoptSelection.value.filter((row) => row.decision !== 'disputed')
  if (!adoptable.length) {
    ElMessage.warning('没有可采纳的用例（已勾选的都被标记为有异议）')
    return
  }
  adopting.value = true
  try {
    const result = await caseApi.adopt({
      projectId: adoptForm.projectId,
      moduleId: adoptForm.moduleId,
      requirementId: adoptForm.requirementId,
      versionId: adoptForm.versionId,
      cases: adoptable,
      // recordId + case 是后端幂等键：双击/重试直接回传首次结果
      recordId: loadedRecordId.value ?? undefined,
    })
    const rate = Math.round((result.revision?.revisionRate ?? 0) * 100)
    ElMessage.success(`已采纳 ${result.count} 条用例（修订率 ${rate}%）`)
    markAdopted('case', `用例 × ${result.count}`)
    adoptVisible.value = false
    await badgeStore.load()
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    adopting.value = false
  }
}

const reportAdoptVisible = ref(false)
const reportAdopting = ref(false)
const reportPeriod = ref<[string, string] | null>(null)
const reportTypeOptions = [
  { label: '测试总结', value: 'summary' },
  { label: '迭代报告', value: 'iteration' },
  { label: '回归报告', value: 'regression' },
  { label: '验收报告', value: 'acceptance' },
]
const reportForm = reactive({
  projectId: null as number | null,
  versionId: null as number | null,
  title: '',
  reportType: 'iteration',
})
const reportVersionOptions = ref<Array<{ label: string; value: number }>>([])

/** 采纳报告弹窗的版本下拉跟随弹窗里选的项目。 */
async function loadReportVersionOptions(): Promise<void> {
  const pid = reportForm.projectId
  reportForm.versionId = null
  reportVersionOptions.value = []
  if (!pid) {
    return
  }
  try {
    const result = await projectVersionApi.list(pid)
    if (reportForm.projectId === pid) {
      reportVersionOptions.value = result.list.map((item) => ({
        label: item.versionCode,
        value: item.id as number,
      }))
    }
  } catch {
    reportVersionOptions.value = []
  }
}

function onReportProjectChange(): void {
  void loadReportVersionOptions()
}

async function openAdoptReport(): Promise<void> {
  reportForm.projectId = appStore.currentProjectId
  await loadReportVersionOptions()
  if (reportVersionOptions.value.some((item) => item.value === versionId.value)) {
    reportForm.versionId = versionId.value
  }
  reportForm.title = `${spec.value?.label ?? '测试报告'} ${new Date().toLocaleDateString('zh-CN')}`
  reportForm.reportType = 'iteration'
  reportPeriod.value = null
  reportAdoptVisible.value = true
}

async function confirmAdoptReport(): Promise<void> {
  if (!reportForm.projectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!reportForm.title.trim()) {
    ElMessage.warning('标题为必填项')
    return
  }
  reportAdopting.value = true
  try {
    const report = await reportApi.adopt({
      projectId: reportForm.projectId,
      versionId: reportForm.versionId,
      title: reportForm.title,
      reportType: reportForm.reportType,
      periodStart: reportPeriod.value?.[0] ?? '',
      periodEnd: reportPeriod.value?.[1] ?? '',
      content: output.value,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success('已采纳为报告草稿')
    markAdopted('report', '报告草稿')
    reportAdoptVisible.value = false
    await badgeStore.load()
    void router.push(`/reports/${report.id}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '采纳失败')
  } finally {
    reportAdopting.value = false
  }
}

/** 脚本产出的入库类别：web / app / api 跟随「目标类型」，性能脚本单独入库。 */
type AutomationCategory = 'web' | 'app' | 'api' | 'performance'

const automationCategory = computed<AutomationCategory>(() => {
  const target = values.targetType ?? 'web'
  if (target === 'app' || target === 'api') {
    return target
  }
  return 'web'
})

const automationScriptButtonLabel = computed(() => {
  const labels: Record<AutomationCategory, string> = {
    web: 'web自动化脚本',
    app: 'app自动化脚本',
    api: '接口自动化脚本',
    performance: '性能测试脚本',
  }
  return labels[automationCategory.value]
})

const importingScript = ref(false)
const importingSqlScript = ref(false)

/** 脚本名：优先用场景首行，其次用项目名，避免生成一串无意义的名字。 */
function scriptNameOf(category: AutomationCategory): string {
  const scenario = (values.scenario ?? '').split('\n')[0].trim()
  const project = (values.projectName ?? '').trim()
  const fallback = category === 'performance' ? '性能脚本' : '自动化脚本'
  return (scenario || project || fallback).slice(0, 60)
}

/**
 * 一键入库：把产出的代码块存成脚本资产，并跳到对应管理页。
 * 后端会按类别从产出里挑代码块（性能取 xml、其余取 python），前端只管传原文。
 * ai=true 时编号走 AI_ 前缀独立序列（AI_AUTO-W / AI_AUTO-A / AI_AUTO-I / AI_PERF），
 * 与人工创建脚本互不干扰。
 */
/** 入库前确认脚本归属项目：默认当前项目，允许改（脚本资产按项目归档）。 */
const scriptProjectVisible = ref(false)
const scriptProjectId = ref<number | null>(null)
const pendingScriptCategory = ref<AutomationCategory | null>(null)

function askImportToAutomation(category: AutomationCategory): void {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  pendingScriptCategory.value = category
  scriptProjectId.value = appStore.currentProjectId
  scriptProjectVisible.value = true
}

async function confirmImportToAutomation(): Promise<void> {
  const category = pendingScriptCategory.value
  if (!category) return
  if (!scriptProjectId.value) {
    ElMessage.warning('请选择项目')
    return
  }
  scriptProjectVisible.value = false
  await importToAutomation(category, scriptProjectId.value)
}

async function importToAutomation(category: AutomationCategory, projectId: number): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  importingScript.value = true
  try {
    const script = await automationApi.createFromOutput({
      output: output.value,
      category,
      name: scriptNameOf(category),
      projectId,
      // 功能点只对当前项目有效：改了归属项目就不能再带旧节点
      moduleId: projectId === appStore.currentProjectId ? moduleId.value ?? undefined : undefined,
      description: values.scenario ?? '',
      framework: category === 'performance' ? 'jmeter' : values.framework ?? '',
      language: category === 'performance' ? 'xml' : 'python',
      appPlatforms:
        category === 'app' ? (multiValues.appPlatforms ?? []).join(',') : '',
      targetType: category === 'performance' ? 'performance' : category,
      source: 'ai',
      ai: true,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success(`已入库：${script.scriptNo}`)
    await badgeStore.load()
    await router.push(`/automation/${category}`)
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '入库失败')
  } finally {
    importingScript.value = false
  }
}

/**
 * 一键入库：把 SQL 造数产出存成数据库脚本资产，编号走 AI_SQL-xxx 独立序列。
 */
async function importToSqlScript(): Promise<void> {
  if (!output.value.trim()) {
    ElMessage.warning('暂无产出')
    return
  }
  importingSqlScript.value = true
  try {
    const script = await sqlScriptApi.create({
      name: sqlScriptName(),
      content: output.value,
      projectId: appStore.currentProjectId ?? undefined,
      description: values.intent ?? values.schemaDesc ?? '',
      ai: true,
      recordId: loadedRecordId.value ?? undefined,
    })
    ElMessage.success(`已入库：${script.scriptNo}`)
    await badgeStore.load()
    await router.push('/sql-scripts')
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '入库失败')
  } finally {
    importingSqlScript.value = false
  }
}

/** SQL 脚本名：优先用意图首行，其次用项目名。 */
function sqlScriptName(): string {
  const intent = (values.intent ?? '').split('\n')[0].trim()
  const project = (values.projectName ?? '').trim()
  return (intent || project || 'SQL 造数脚本').slice(0, 60)
}

const pageActive = ref(true)
let mountedOnce = false

watch(
  () => [route.query.text, route.query.textToken],
  () => {
    // keep-alive 下其他页面的查询变化也会触发，隐藏时不能清掉本页填好的内容
    if (!pageActive.value) {
      return
    }
    if (route.query.text || route.query.textToken) {
      resetValues()
    }
  },
)

onActivated(() => {
  pageActive.value = true
  const id = Number(route.query.recordId ?? 0)
  if (mountedOnce && id !== (loadedRecordId.value ?? 0)) void loadPipelineRecord()
})

onDeactivated(() => {
  pageActive.value = false
  // 切页不中止旧流会让模型产出继续落到看不见的组件里：离开页面时直接取消
  if (running.value) {
    cancelled.value = true
    streamAbort?.abort()
    if (activeTaskId) {
      void labApi.cancelTask(activeTaskId).catch(() => {})
    }
  }
})
watch(capability, () => {
  // 换能力先断旧流：旧产出的增量帧不允许追加到新能力的产出区
  if (running.value) {
    cancelled.value = true
    streamAbort?.abort()
    if (activeTaskId) {
      void labApi.cancelTask(activeTaskId).catch(() => {})
    }
  }
  running.value = false
  resetValues()
  resetOutputViewFormat()
  output.value = ''
  loadedRecordId.value = null
  excelArtifact.value = null
  reasoning.value = ''
  finished.value = false
  cancelled.value = false
  reviewRequired.value = false
  reviewUnknown.value = false
  truncated.value = false
  rejected.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  dedupInfo.value = null
  xmindTree.value = []
  // 换能力就换一套模板：类别不同，已选模板不能再沿用
  useTemplate.value = false
  templateId.value = null
  templateOptions.value = []
  // 换能力就换一批历史：列表、计数、当前查看的记录都要跟着清掉
  outputTab.value = 'current'
  history.value = []
  historyTotal.value = 0
  historyPage.value = 1
  historyDetail.value = null
  compareMode.value = false
  compareIds.value = []
  compareDiff.value = null
  void loadHistory(1)
})

async function loadPipelineRecord(): Promise<void> {
  const id = Number(route.query.recordId ?? 0)
  output.value = ''
  resetOutputViewFormat()
  model.value = ''
  latencyMs.value = 0
  finished.value = false
  cancelled.value = false
  reviewUnknown.value = false
  truncated.value = false
  rejected.value = false
  adoptedTargets.value = []
  adoptedSummaries.value = []
  loadedRecordId.value = null
  if (!id) return
  try {
    const record = await recordApi.get(id)
    if (record.capability !== capability.value) {
      ElMessage.warning('该执行记录与当前能力不匹配')
      return
    }
    output.value = record.outputText
    model.value = record.model
    latencyMs.value = record.latencyMs ?? 0
    finished.value = Boolean(record.outputText)
    reviewRequired.value = record.reviewRequired
    // 深链/刷新打开历史记录时按记录真实状态还原：驳回是终态，采纳入口必须保持禁用
    rejected.value = record.reviewStatus === 'rejected'
    for (const item of record.adoptions ?? []) {
      markAdopted(item.target, adoptedSummaryOf(item.target, item.payload))
    }
    loadedRecordId.value = record.id
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : '加载流水线产出失败')
  }
}

watch(() => route.query.recordId, () => {
  if (pageActive.value) void loadPipelineRecord()
})

onMounted(async () => {
  // 表单初值只依赖静态配置与路由参数，必须先于任何 await 落定：
  // 放在异步加载之后会在慢后端下晚到，把用户已切换的数据模式/已填内容重置掉
  resetValues()
  await labStore.loadAllCapabilities()
  if (!spec.value) {
    // 能力已下线的旧书签：留在只有裸编码的空壳页没有意义，退回能力总览
    ElMessage.warning('该能力已下线，已返回能力总览')
    void router.replace('/lab')
    return
  }
  resetOutputViewFormat()
  await labStore.loadModuleOptions(appStore.currentProjectId ?? undefined)
  syncModulePath()
  await loadVersionOptions()
  if (route.query.recordId) {
    await loadPipelineRecord()
  }
  void loadHistory(1)
  void categoryStore.load()
  window.addEventListener('paste', onPaste)
  mountedOnce = true
})

onUnmounted(() => {
  window.removeEventListener('paste', onPaste)
  // 页面销毁后附件不再可用，顺手清掉，避免 data/attachments 残留
  const ids = [
    ...documents.value.map((item) => item.attachmentId),
    ...images.value.map((item) => item.attachmentId),
  ]
  void Promise.allSettled(ids.map((id) => labApi.deleteAttachment(id)))
})

async function loadVersionOptions(): Promise<void> {
  const projectId = appStore.currentProjectId
  if (!projectId) {
    versionOptions.value = []
    return
  }
  try {
    const result = await projectVersionApi.list(projectId)
    versionOptions.value = result.list.map((item) => ({
      label: item.versionCode,
      value: item.id as number,
    }))
  } catch {
    versionOptions.value = []
  }
}

watch(
  () => appStore.currentProjectId,
  (projectId) => {
    /** 换项目后原来的功能点、版本都属于上一个项目，留着会把资产挂错地方。 */
    moduleId.value = null
    versionId.value = null
    void labStore.loadModuleOptions(projectId ?? undefined)
    void loadVersionOptions()
  },
)

watch(moduleId, () => {
  syncModulePath()
})

// 目标类型变化时，框架候选项随之变化，已选框架不再适用就自动切换
watch(
  () => values.targetType,
  () => {
    syncFrameworkOptions()
  },
)

// 鸿蒙只能上 Hypium、iOS / Android 上 Appium，平台一改框架候选项就要重算
watch(
  () => (multiValues.appPlatforms ?? []).join(','),
  () => {
    syncFrameworkOptions()
  },
)
</script>

<style scoped>
.cap-tag {
  margin-left: 8px;
  vertical-align: middle;
}

/* 标题下方的提示词来源与说明 */
.cap-sub {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: -4px 0 12px;
  font-size: 13px;
  color: var(--aitp-text-weak);
}

.cap-sub__prompt {
  font-family: 'Cascadia Mono', Consolas, monospace;
  padding: 1px 6px;
  border: 1px solid var(--aitp-border);
  border-radius: 4px;
  background: var(--aitp-subtle);
}

/* 两条生成路径的切换：SQL 走模型，文件走本机 */
.cap-mode {
  margin: 0 0 12px;
}

.cap-field-label {
  /* 标签列窄，"选填"标记放不下时整体换到下一行，别把标签文字拆散 */
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 2px 6px;
  width: 100%;
}

.cap-field-label__text {
  white-space: nowrap;
}

.cap-field-optional {
  font-size: 11px;
  height: 18px;
  padding: 0 4px;
}

.cap-field-select {
  width: 100%;
}

/* 产出物模板：开关 + 同类模板下拉 */
.cap-template {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  width: 100%;
}

.cap-template__select {
  width: 240px;
}

.cap-template__kind {
  margin-left: 8px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-template__hint {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

/* 附件区：文档导入 + 图片贴入 */
.cap-attachments {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.cap-attachments__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.cap-attachments__hint {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-attachments__docs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.cap-attachments__list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.cap-attachment {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
}

.cap-attachment__thumb {
  width: 56px;
  height: 40px;
  object-fit: cover;
  border-radius: 4px;
  background: var(--aitp-bg);
}

.cap-attachment__meta {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  flex: 1;
  min-width: 0;
}

.cap-attachment__name {
  font-size: 12px;
  color: var(--aitp-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.cap-layout {
  display: grid;
  grid-template-columns: minmax(340px, 460px) 1fr;
  gap: 12px;
  align-items: start;
}

.cap-input {
  max-height: calc(100vh - 150px);
  overflow-y: auto;
}

.cap-output {
  min-height: 420px;
  /* 长产出限制产出区自身滚动，操作条吸顶，不用滚回页面顶部才能复制/下载 */
  max-height: calc(100vh - 150px);
  overflow-y: auto;
}

.cap-output__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 10px;
}

.cap-output__loading {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--aitp-text-weak);
  margin-bottom: 10px;
}

/* 本次执行生成的 Excel 产出：一条常驻的下载条 */
.cap-artifact {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  margin-bottom: 10px;
  border: 1px solid var(--el-color-success-light-5, #b3e19d);
  border-radius: 6px;
  background: var(--aitp-subtle);
}

.cap-artifact__body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-width: 0;
}

.cap-artifact__title {
  font-size: 13px;
  font-weight: 600;
}

.cap-artifact__meta {
  font-size: 12px;
  color: var(--aitp-text-weak);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---- 历史产出：左列表 + 右原文 ---- */
.cap-history {
  display: grid;
  grid-template-columns: minmax(200px, 240px) 1fr;
  gap: 12px;
  align-items: start;
}

.cap-history__side {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding-right: 12px;
  border-right: 1px solid var(--aitp-border);
}

.cap-history__list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: calc(100vh - 340px);
  min-height: 280px;
  overflow-y: auto;
}

.cap-history__item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  width: 100%;
  padding: 8px 10px;
  text-align: left;
  font: inherit;
  color: var(--aitp-text);
  background: var(--aitp-panel);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  cursor: pointer;
  transition: all 0.15s;
}

.cap-history__item:hover {
  border-color: var(--el-color-primary);
  background: var(--aitp-hover);
}

.cap-history__item.is-active {
  border-color: var(--el-color-primary);
  background: var(--aitp-primary-soft);
}

.cap-history__item.is-compared {
  border-color: var(--el-color-success);
  background: var(--el-color-success-light-9, #f0f9eb);
}

.cap-history__item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cap-history__time {
  font-size: 12px;
  color: var(--aitp-text-weak);
  white-space: nowrap;
}

.cap-history__summary {
  font-size: 13px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  word-break: break-word;
}

.cap-history__meta {
  display: flex;
  gap: 10px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

.cap-history__pager {
  justify-content: center;
}

.cap-history__view {
  min-width: 0;
  max-height: calc(100vh - 340px);
  overflow-y: auto;
}

.cap-history__view-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  padding-bottom: 8px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--aitp-border);
}

.cap-history__view-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  min-width: 0;
}

.cap-history__view-actions {
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.cap-history__view-actions :deep(.el-button + .el-button) {
  margin-left: 8px;
}

.cap-output__json {
  background: var(--aitp-subtle);
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  padding: 12px;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: 'Cascadia Mono', Consolas, monospace;
  font-size: 12px;
  margin: 0;
}

.cap-refs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--aitp-border);
}

.cap-refs__title {
  font-size: 13px;
  color: var(--aitp-text-weak);
}

.cap-refs__item {
  cursor: pointer;
}

.egress-alert {
  margin-top: 4px;
}

/*
 * 操作按钮会换行（面板窄的时候），用 gap 统一控制横竖间距。
 * Element Plus 默认给相邻按钮加 margin-left:12px，换行后第一颗按钮会多出一个左边距、
 * 两行之间也会顶在一起，这里把它清掉改由 gap 负责。
 */
.cap-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 12px;
  width: 100%;
}

.cap-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.cap-actions__hint {
  font-size: 12px;
  line-height: 1.5;
  color: var(--aitp-text-weak);
}

/* 产出物操作条：复制 / 下载 / 导出 / 采纳 / 入库都挂在产出区；吸顶不随长产出滚走 */
.cap-output__actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  position: sticky;
  top: 0;
  z-index: 2;
  padding: 6px 0;
  background: var(--aitp-panel);
}

.cap-output__actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.adopt-alert {
  margin-top: 12px;
}

/* GAP-29：去重结论贴着采纳表，勾没勾上少的条数要当场看得见 */
.adopt-dedup {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  padding: 9px 12px;
  border: 1px solid color-mix(in srgb, var(--aitp-note-warning) 16%, transparent);
  border-left: 3px solid var(--aitp-note-warning);
  border-radius: 10px;
  background: color-mix(in srgb, var(--aitp-note-warning) 5%, var(--aitp-panel));
}

.adopt-dedup__text {
  flex: 1;
  font-size: 12px;
  line-height: 1.6;
}

.adopt-dup-title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

/* 采纳修订率：AI 原样 / 改过 / 手工 一条常驻统计 */
.adopt-revision {
  margin-top: 8px;
  font-size: 12px;
  color: var(--aitp-text-weak);
}

/* 采纳弹窗按类型勾选的分组条 */
.adopt-type-filter {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  padding: 6px 10px;
  border: 1px solid var(--aitp-border);
  border-radius: 8px;
  background: var(--aitp-subtle);
}

.adopt-type-filter__label {
  font-size: 12px;
  color: var(--aitp-text-weak);
}

/* ---- 两轮差异对照 ---- */
.compare-summary {
  margin-bottom: 12px;
}

.compare-group-title {
  margin: 14px 0 6px;
  font-size: 13px;
  color: var(--aitp-text);
}

.compare-row {
  padding: 6px 10px;
  margin-bottom: 4px;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.6;
  word-break: break-all;
}

.compare-row--added {
  background: var(--el-color-success-light-9, #f0f9eb);
  color: var(--el-color-success);
}

.compare-row--removed {
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger);
  text-decoration: line-through;
}

.compare-row--modified {
  display: flex;
  align-items: baseline;
  gap: 8px;
  background: var(--el-color-warning-light-9, #fdf6ec);
}

.compare-row--modified .compare-before {
  color: var(--el-color-danger);
  text-decoration: line-through;
}

.compare-row--modified .compare-arrow {
  color: var(--aitp-text-weak);
  flex-shrink: 0;
}

.compare-row--modified .compare-after {
  color: var(--el-color-success);
}

/* 生成去重结论块：需求导入/测试点等非采纳弹窗路径也能看到判重过程 */
.cap-dedup {
  margin-top: 12px;
  padding: 10px 12px;
  border: 1px solid var(--aitp-border);
  border-left: 3px solid var(--el-color-info);
  border-radius: 10px;
  background: var(--aitp-panel);
}

.cap-dedup__head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.cap-dedup__title {
  font-weight: 600;
  font-size: 13px;
}

.cap-dedup__hint {
  font-size: 12px;
}

.cap-dedup__alert {
  margin-bottom: 8px;
}

.cap-dedup__metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  margin-bottom: 6px;
}

.cap-dedup__metrics strong {
  font-size: 14px;
}

.cap-dedup__notes {
  margin: 0 0 8px;
  padding-left: 18px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--el-color-warning);
}

.mask-preview {
  margin-top: 12px;
  border: 1px solid var(--aitp-border);
  border-radius: 6px;
  overflow: hidden;
}

.mask-preview__row {
  display: flex;
  justify-content: space-between;
  padding: 8px 12px;
  font-size: 13px;
}

.mask-preview__row + .mask-preview__row {
  border-top: 1px solid var(--aitp-border);
}

.mask-preview__note {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
}
</style>
