import { useEffect, useRef, useState } from "react";
import { Check, Copy, Terminal, X } from "lucide-react";
import { quickApi, type McpConfigResponse } from "./quickTypes";

type ClientKey = "claude" | "cursor" | "band" | "http";

const CLIENT_GUIDES: Record<ClientKey, { title: string; pathNote: string; steps: string[] }> = {
  claude: {
    title: "Claude Desktop",
    pathNote: "macOS: ~/Library/Application Support/Claude/claude_desktop_config.json",
    steps: [
      "Open Claude Desktop -> Settings -> Developer -> Edit Config.",
      "Merge the mcpServers JSON below into claude_desktop_config.json (keep your existing keys).",
      "Fully quit (Cmd+Q) and reopen Claude Desktop so it spawns the local Python stdio server.",
    ],
  },
  http: {
    title: "ChatGPT / Claude Web",
    pathNote: "Streamable HTTP MCP endpoint: http://127.0.0.1:8000/mcp",
    steps: [
      "Browser chatbots (chatgpt.com & claude.ai) cannot run local stdio commands or reach 127.0.0.1 directly.",
      "Expose your running HTTP MCP server with a tunnel: npx cloudflared tunnel --url http://127.0.0.1:8000",
      "Paste the generated https://<tunnel>.trycloudflare.com/mcp URL into ChatGPT Developer Connectors or Claude Web Custom Connectors.",
    ],
  },
  cursor: {
    title: "Cursor",
    pathNote: "Global: ~/.cursor/mcp.json (or project .cursor/mcp.json)",
    steps: [
      "Open Cursor Settings -> MCP -> Add new global MCP server.",
      "Paste the JSON block below and save.",
      "Verify all 5 RankMemory tools show green in Agent chat.",
    ],
  },
  band: {
    title: "Band AI Desktop",
    pathNote: "Agent Actions -> MCP -> Add external server (stdio)",
    steps: [
      "Open Band AI Desktop and select your agent.",
      "Go to Agent Actions -> MCP -> Add Server and paste the command + args below.",
      "Restart the session and confirm all 5 RankMemory tools appear.",
    ],
  },
};

export function QuickMcpModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeBtnRef = useRef<HTMLButtonElement>(null);
  const [clientTab, setClientTab] = useState<ClientKey>("claude");
  const [platform, setPlatform] = useState<"macos" | "windows">("macos");
  const [copied, setCopied] = useState(false);
  const [config, setConfig] = useState<McpConfigResponse | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      closeBtnRef.current?.focus();
      quickApi.mcpConfig().then(setConfig).catch(() => {});
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  const liveHttpUrl = config?.http_mcp_url || `${window.location.origin}/mcp`;
  const isLocalHttp = liveHttpUrl.startsWith("http://127.0.0.1") || liveHttpUrl.startsWith("http://localhost");
  const jsonPayload =
    clientTab === "http"
      ? isLocalHttp
        ? [
            `# Local Streamable HTTP MCP Endpoint`,
            liveHttpUrl,
            "",
            "# Expose over HTTPS for ChatGPT / Claude Web Connectors:",
            "npx cloudflared tunnel --url http://127.0.0.1:8000",
            "# Then connect: https://<random-subdomain>.trycloudflare.com/mcp",
          ].join("\n")
        : [
            `# Public Streamable HTTP MCP Endpoint`,
            liveHttpUrl,
            "",
            `# Prompt to give your AI assistant once connected:`,
            `Use the RankMemory MCP tool scan_url to audit https://example.com, check blocked_tactics from Hindsight, and run generate_fix_pack.`,
          ].join("\n")
      : JSON.stringify(
          platform === "macos"
            ? config?.macos_config || {
                mcpServers: {
                  rankmemory: {
                    command: "backend/.venv/bin/python",
                    args: ["backend/rankmemory_mcp.py", "--api", "http://127.0.0.1:8000"],
                  },
                },
              }
            : config?.windows_config || {
                mcpServers: {
                  rankmemory: {
                    command: "backend\\.venv\\Scripts\\python.exe",
                    args: ["backend\\rankmemory_mcp.py", "--api", "http://127.0.0.1:8000"],
                  },
                },
              },
          null,
          2,
        );

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(jsonPayload);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  const guide = CLIENT_GUIDES[clientTab];

  return (
    <dialog
      ref={dialogRef}
      className="quick-dialog"
      aria-labelledby="mcp-dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      <div className="quick-dialog-head">
        <div>
          <h2 id="mcp-dialog-title">
            <Terminal size={18} /> Universal Open MCP Connector
          </h2>
          <p>Works with any MCP host. Same 5 tools across Claude Desktop, Cursor, and Band AI Desktop.</p>
        </div>
        <button ref={closeBtnRef} type="button" className="ghost" aria-label="Close MCP modal" onClick={onClose}>
          <X size={16} />
        </button>
      </div>

      <div className="quick-tabs" role="tablist" aria-label="MCP clients">
        {(["claude", "http", "cursor", "band"] as ClientKey[]).map((key) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={clientTab === key}
            className={clientTab === key ? "quick-tab active" : "quick-tab"}
            onClick={() => setClientTab(key)}
          >
            {CLIENT_GUIDES[key].title}
          </button>
        ))}
      </div>

      <div className="quick-mcp-meta">
        <small>{guide.pathNote}</small>
        <div className="quick-os-switch" role="group" aria-label="Operating system">
          <button
            type="button"
            className={platform === "macos" ? "quick-pill active" : "quick-pill"}
            onClick={() => setPlatform("macos")}
          >
            macOS
          </button>
          <button
            type="button"
            className={platform === "windows" ? "quick-pill active" : "quick-pill"}
            onClick={() => setPlatform("windows")}
          >
            Windows
          </button>
        </div>
      </div>

      <ol className="quick-steps">
        {guide.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>

      <div className="quick-code-wrap">
        <div className="quick-code-bar">
          <span>rankmemory-mcp.json</span>
          <button type="button" className="quick-pill" onClick={handleCopy}>
            {copied ? <Check size={14} /> : <Copy size={14} />}
            {copied ? "Copied" : "Copy JSON"}
          </button>
        </div>
        <pre className="quick-pre">{jsonPayload}</pre>
      </div>

      <div className="quick-tools-list">
        <small>Exposed tools:</small>
        <div className="quick-tool-chips">
          {(config?.tools || ["scan_url", "generate_fix_pack", "recall_seo_memory", "get_fix_history", "reset_demo_site"]).map(
            (tool) => (
              <code key={tool}>{tool}</code>
            ),
          )}
        </div>
      </div>
    </dialog>
  );
}
