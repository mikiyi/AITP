/**
 * E2E 全局准备：拉起隔离工装并播种，绝不碰正式 8760 / data/aitp.db。
 *  - mock 模型: 默认 18790(openai)/18791(ollama)
 *  - 后端: 默认 8762 + 临时库
 *  - vite: 默认 5601 代理到隔离后端
 * 状态写入按后端端口区分的文件，供 teardown 清理。
 */
import { spawn, type ChildProcess } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { E2E_BACKEND_URL, E2E_OLLAMA_URL, E2E_PORTS, E2E_STATE_FILE, E2E_VITE_URL } from './isolation'

const here = path.dirname(fileURLToPath(import.meta.url))
const frontendDir = path.resolve(here, '..')
const root = path.resolve(frontendDir, '..')
const python = path.join(root, '.venv', 'Scripts', 'python.exe')

const BACKEND = E2E_BACKEND_URL
const VITE = E2E_VITE_URL

interface State { tmp: string; pids: number[] }

async function waitHttp(url: string, tries = 180): Promise<void> {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(url)
      if (r.status < 500) return
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 500))
  }
  throw new Error(`等待 ${url} 超时`)
}

function start(cmd: string, args: string[], cwd: string, env: NodeJS.ProcessEnv, log: string): ChildProcess {
  const out = fs.openSync(log, 'a')
  const child = spawn(cmd, args, { cwd, env: { ...process.env, ...env }, stdio: ['ignore', out, out], detached: false })
  return child
}

async function api(method: string, p: string, body?: unknown): Promise<any> {
  const r = await fetch(`${BACKEND}/api/v1${p}`, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  return r.json()
}

export default async function globalSetup(): Promise<void> {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'aitp-e2e-'))
  const pids: number[] = []

  // 1. mock 模型
  const mock = start(python, ['-u', 'backend/scripts/mock_openai_server.py', '--port', String(E2E_PORTS.mock), '--ollama-port', String(E2E_PORTS.ollama)], root, { PYTHONIOENCODING: 'utf-8' }, path.join(tmp, 'mock.log'))
  pids.push(mock.pid!)

  // 2. 隔离后端
  const backend = start(python, ['-u', '-X', 'utf8', 'backend/run.py'], root, {
    AITP_PORT: String(E2E_PORTS.backend),
    AITP_DB_PATH: path.join(tmp, 'e2e.db'),
    AITP_LOG_PATH: path.join(tmp, 'e2e.log'),
    AITP_DEPLOY_LOG_PATH: path.join(tmp, 'deploy.log'),
    AITP_SECRET_KEY_PATH: path.join(tmp, '.secret_key'),
    // 本地知识池索引也落到临时目录：绝不往正式 data/local_pool 写测试索引
    AITP_POOL_INDEX_DIR: path.join(tmp, 'local_pool'),
    PYTHONIOENCODING: 'utf-8',
  }, path.join(tmp, 'backend.log'))
  pids.push(backend.pid!)
  await waitHttp(`${BACKEND}/api/v1/health`)

  // 3. 播种：示例项目 + 本地 mock AI 档案（默认，零额度）
  await api('POST', '/onboarding/demo')
  // 关掉首启引导，避免遮罩挡住 E2E 交互
  await api('POST', '/onboarding', { action: 'complete' })
  await api('POST', '/settings/ai/profiles', {
    name: 'E2E 本地 mock', provider: 'ollama', protocol: 'ollama_native',
    baseUrl: E2E_OLLAMA_URL, model: 'mock-qwen3:1.7b',
    isLocal: true, isActive: true, isDefault: true, priority: 999,
  })

  // 4. vite dev
  const vite = start(process.execPath, [path.join(frontendDir, 'node_modules', 'vite', 'bin', 'vite.js'), '--port', String(E2E_PORTS.vite), '--host', '127.0.0.1', '--strictPort'], frontendDir, {
    AITP_DEV_PORT: String(E2E_PORTS.vite), AITP_PROXY_TARGET: BACKEND,
    AITP_VITE_CACHE_DIR: path.join(tmp, 'vite-cache'),
  }, path.join(tmp, 'vite.log'))
  pids.push(vite.pid!)
  await waitHttp(VITE)

  const state: State = { tmp, pids }
  fs.writeFileSync(path.join(here, E2E_STATE_FILE), JSON.stringify(state))
}
