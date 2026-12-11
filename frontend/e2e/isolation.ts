const port = (name: string, fallback: number): number => Number(process.env[name] || fallback)

export const E2E_PORTS = {
  backend: port('AITP_E2E_BACKEND_PORT', 8762),
  // 5355–5454 落在 Windows 动态保留段内（netsh interface ipv4 show excludedportrange），
  // 本机 vite 会 EACCES 起不来，故用保留段外的端口。
  vite: port('AITP_E2E_VITE_PORT', 5601),
  mock: port('AITP_E2E_MOCK_PORT', 18790),
  ollama: port('AITP_E2E_OLLAMA_PORT', 18791),
}

export const E2E_BACKEND_URL = `http://127.0.0.1:${E2E_PORTS.backend}`
export const E2E_VITE_URL = `http://127.0.0.1:${E2E_PORTS.vite}`
export const E2E_OLLAMA_URL = `http://127.0.0.1:${E2E_PORTS.ollama}`
export const E2E_STATE_FILE = `.state-${E2E_PORTS.backend}.json`
