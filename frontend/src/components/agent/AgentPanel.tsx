import React, { useEffect, useRef, useState } from "react";
import { Activity, Bot, CheckCircle2, Send, XCircle } from "lucide-react";
import { framelabApi } from "../../services/framelabApi";
import type { AgentActivityEvent, AgentRun } from "../../types/api";
import { StatusBadge } from "../common/StatusBadge";

interface AgentPanelProps {
  projectId: string | null;
  onTimelineMutated?: () => void;
}

export const AgentPanel: React.FC<AgentPanelProps> = ({ projectId, onTimelineMutated }) => {
  const [tab, setTab] = useState<"chat" | "activity">("chat");
  const [prompt, setPrompt] = useState("");
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [events, setEvents] = useState<AgentActivityEvent[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    setRuns([]);
    setEvents([]);
    setConversationId(undefined);
    setError(null);
    return () => {
      esRef.current?.close();
    };
  }, [projectId]);

  const subscribeRun = (runId: string) => {
    esRef.current?.close();
    const es = new EventSource(framelabApi.agentStreamUrl(runId));
    esRef.current = es;

    const handleEvent = (ev: MessageEvent) => {
      try {
        const parsed = JSON.parse(ev.data) as AgentActivityEvent;
        setEvents((prev) => (prev.some((x) => x.id === parsed.id) ? prev : [...prev, parsed]));
      } catch {
        // ignore malformed chunk
      }
    };

    ["queued", "stage", "tool_started", "tool_completed", "approval_required", "approval_decision", "warning", "cancelled", "failed", "completed"].forEach(
      (evt) => es.addEventListener(evt, handleEvent)
    );

    es.addEventListener("done", async () => {
      es.close();
      try {
        const updated = await framelabApi.getAgentRun(runId);
        setRuns((prev) => prev.map((r) => (r.id === runId ? updated : r)));
        if (updated.status === "completed") {
          onTimelineMutated?.();
        }
      } catch {
        // ignore refresh error
      }
    });

    es.onerror = () => {
      es.close();
    };
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || !prompt.trim() || sending) return;
    setSending(true);
    setError(null);
    try {
      const run = await framelabApi.sendAgentChat(projectId, prompt.trim(), conversationId);
      setConversationId(run.conversation_id);
      setRuns((prev) => [...prev, run]);
      setPrompt("");
      subscribeRun(run.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send instruction");
    } finally {
      setSending(false);
    }
  };

  const handleApprove = async (runId: string, decision: "approved" | "rejected") => {
    setError(null);
    try {
      const updated = await framelabApi.approveAgentRun(runId, decision);
      setRuns((prev) => prev.map((r) => (r.id === runId ? updated : r)));
      const evs = await framelabApi.getAgentRunEvents(runId);
      setEvents(evs.events);
      if (decision === "approved") {
        onTimelineMutated?.();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval action failed");
    }
  };

  return (
    <aside className="flex w-[320px] shrink-0 flex-col border-l border-[#2b3345] bg-[#0e1119]">
      <div className="flex items-center justify-between border-b border-[#2b3345] px-[18px] py-4">
        <div className="flex items-center gap-2.5">
          <div className="relative flex h-[34px] w-[34px] items-center justify-center rounded-[10px] bg-[#2e295e]">
            <div className="flex h-[26px] w-[26px] items-center justify-center rounded-[8px] bg-[#8c63f5] text-[15px] font-bold text-[#edf2fc]">
              ✦
            </div>
          </div>
          <div>
            <div className="text-[14px] font-semibold leading-tight text-[#edf2fc]">FrameLab Agent</div>
            <div className="text-[9px] font-medium text-[#47c791]">● Online · Ready</div>
          </div>
        </div>
        <span className="flex h-[30px] w-[32px] items-center justify-center rounded-[8px] bg-[#1b202e] text-[12px] font-bold text-[#94a3ba]">
          ···
        </span>
      </div>

      <div className="mx-4 mt-3 flex h-[34px] rounded-[8px] bg-[#161b26] p-[3px]">
        <button
          onClick={() => setTab("chat")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-[6px] text-[11px] font-medium transition ${
            tab === "chat" ? "bg-[#292e4a] text-[#edf2fc]" : "text-[#8c99ad] hover:text-[#edf2fc]"
          }`}
        >
          <Bot className="h-3.5 w-3.5" /> Chat
        </button>
        <button
          onClick={() => setTab("activity")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-[6px] text-[11px] font-medium transition ${
            tab === "activity" ? "bg-[#292e4a] text-[#edf2fc]" : "text-[#8c99ad] hover:text-[#edf2fc]"
          }`}
        >
          <Activity className="h-3.5 w-3.5" /> Activity ({events.length})
        </button>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto p-3 text-xs">
        {error && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2 text-[11px] text-rose-300">
            {error}
          </div>
        )}

        {tab === "chat" ? (
          runs.length === 0 ? (
            <div className="rounded-lg border border-dashed border-navy-700 p-4 text-center text-[11px] text-slate-400">
              Ask FrameLab Agent to analyse footage, match a reference style, generate an editing plan, or inspect the timeline.
            </div>
          ) : (
            runs.map((run) => (
              <div key={run.id} className="space-y-2">
                <div className="ml-6 rounded-xl rounded-tr-sm bg-electric/20 px-3 py-2 text-slate-100 ring-1 ring-electric/30">
                  {run.instruction}
                </div>
                <div className="mr-4 space-y-2 rounded-xl rounded-tl-sm border border-navy-700 bg-navy-850 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge status={run.status} />
                    <span className="text-[10px] text-slate-500">{run.execution_mode}</span>
                  </div>
                  {run.result_summary && (
                    <p className="whitespace-pre-wrap text-[11px] leading-relaxed text-slate-300">
                      {run.result_summary}
                    </p>
                  )}
                  {run.error_message && (
                    <p className="text-[11px] text-rose-300">{run.error_message}</p>
                  )}
                  {run.status === "awaiting_approval" && (
                    <div className="flex gap-2 pt-1">
                      <button
                        onClick={() => handleApprove(run.id, "approved")}
                        className="flex flex-1 items-center justify-center gap-1 rounded-md bg-emeraldok/20 py-1.5 text-[11px] font-semibold text-emeraldok ring-1 ring-emeraldok/40 hover:bg-emeraldok/30"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                      </button>
                      <button
                        onClick={() => handleApprove(run.id, "rejected")}
                        className="flex flex-1 items-center justify-center gap-1 rounded-md bg-rose-500/20 py-1.5 text-[11px] font-semibold text-rose-300 ring-1 ring-rose-500/40 hover:bg-rose-500/30"
                      >
                        <XCircle className="h-3.5 w-3.5" /> Reject
                      </button>
                    </div>
                  )}
                  {run.tool_executions.length > 0 && (
                    <div className="space-y-1 border-t border-navy-700 pt-2">
                      {run.tool_executions.map((te) => (
                        <div key={te.id} className="flex items-center justify-between text-[10px] text-slate-400">
                          <span className="truncate font-mono text-cyans">{te.tool_name}</span>
                          <StatusBadge status={te.status} />
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))
          )
        ) : events.length === 0 ? (
          <div className="p-4 text-center text-[11px] text-slate-500">No activity events yet.</div>
        ) : (
          events.map((ev) => (
            <div key={ev.id} className="rounded-lg border border-navy-700 bg-navy-850 p-2.5">
              <div className="flex items-center justify-between text-[10px]">
                <span className="font-mono text-violet-300">{ev.stage}</span>
                <span className="text-slate-500">{ev.event_type}</span>
              </div>
              <p className="mt-1 text-[11px] text-slate-300">{ev.message}</p>
            </div>
          ))
        )}
      </div>

      <form onSubmit={handleSend} className="border-t border-navy-700/80 p-3">
        <div className="flex gap-2">
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={!projectId || sending}
            placeholder={projectId ? "Ask Agent to edit or analyse…" : "Select a project first"}
            className="flex-1 rounded-lg border border-navy-700 bg-navy-950 px-3 py-2 text-xs text-slate-100 placeholder-slate-500 focus:border-violetai focus:outline-none disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={!projectId || sending || !prompt.trim()}
            className="flex items-center justify-center rounded-lg bg-violetai px-3 py-2 text-white transition hover:bg-violet-500 disabled:opacity-40"
          >
            <Send className="h-3.5 w-3.5" />
          </button>
        </div>
      </form>
    </aside>
  );
};

