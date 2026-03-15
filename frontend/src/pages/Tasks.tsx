// src/pages/Tasks.tsx
import React, { useEffect, useMemo, useRef, useState } from "react";
import { listTasks, createTask, updateTask, deleteTask, type Task } from "../lib/api";

/** Utils */
const pad2 = (n: number) => (n < 10 ? `0${n}` : `${n}`);
const toISODate = (d: Date) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const todayISO = () => toISODate(new Date());
const parseISO = (s?: string | null) => (s ? new Date(`${s.slice(0, 10)}T00:00:00`) : null);
const isSameDay = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

const TASK_ITEM_MIN_H = 96; // ajuste se quiser 88/104

function classifyDue(due?: string | null) {
  if (!due) return "none" as const;
  const d = parseISO(due)!;
  const t = parseISO(todayISO())!;
  if (d < t) return "overdue" as const;
  if (isSameDay(d, t)) return "today" as const;
  return "upcoming" as const;
}
function dueLabel(due?: string | null) {
  if (!due) return "Sem prazo";
  const cls = classifyDue(due);
  const base = due.slice(0, 10);
  if (cls === "overdue") return `Venceu: ${base}`;
  if (cls === "today") return `Vence hoje: ${base}`;
  return `Vence: ${base}`;
}
function byDueAsc(a: Task, b: Task) {
  if (!a.due_date && !b.due_date) return 0;
  if (!a.due_date) return 1;
  if (!b.due_date) return -1;
  return a.due_date.localeCompare(b.due_date);
}

type Filter = "all" | "open" | "today" | "overdue" | "done";
type ViewMode = "list" | "calendar";

export default function Tasks() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<Filter>("open");
  const [view, setView] = useState<ViewMode>("list");
  const [isMobile, setIsMobile] = useState(window.innerWidth < 768);

  useEffect(() => {
    const handleResize = () => setIsMobile(window.innerWidth < 768);
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  // form
  const [title, setTitle] = useState("");
  const [due, setDue] = useState<string>(todayISO());
  const [notes, setNotes] = useState<string>("");
  const [showNotes, setShowNotes] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  // edição inline
  const [editingId, setEditingId] = useState<string | number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editNotes, setEditNotes] = useState("");
  const [feedback, setFeedback] = useState<{ type: "success" | "error"; message: string } | null>(null);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const ts = await listTasks();
        setTasks(ts);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const open = useMemo(() => tasks.filter((t) => t.status === "open"), [tasks]);
  const done = useMemo(() => tasks.filter((t) => t.status === "done"), [tasks]);

  const filtered = useMemo(() => {
    let data = tasks;
    if (filter === "open") data = tasks.filter((t) => t.status === "open");
    if (filter === "done") data = tasks.filter((t) => t.status === "done");
    if (filter === "today")
      data = tasks.filter((t) => t.status === "open" && classifyDue(t.due_date) === "today");
    if (filter === "overdue")
      data = tasks.filter((t) => t.status === "open" && classifyDue(t.due_date) === "overdue");
    return [...data].sort(byDueAsc);
  }, [tasks, filter]);

  // ações
  async function add() {
    const t = title.trim();
    if (!t) return;

    const optimistic: Task = {
      id: `temp-${Date.now()}`,
      title: t,
      status: "open",
      due_date: due || null,
      notes: showNotes && notes.trim() ? notes.trim() : null,
    } as Task;

    setTasks((prev) => [optimistic, ...prev]);
    setTitle("");
    if (showNotes) setNotes("");
    setTimeout(() => inputRef.current?.focus(), 0);

    try {
      const saved = await createTask({ title: t, due_date: due || null, notes: optimistic.notes });
      setTasks((prev) => [saved, ...prev.filter((x) => x.id !== optimistic.id)]);
      setFeedback({ type: "success", message: "Tarefa criada." });
      setTimeout(() => setFeedback(null), 3000);
    } catch {
      setTasks((prev) => prev.filter((x) => x.id !== optimistic.id));
      setFeedback({ type: "error", message: "Falha ao criar tarefa." });
      setTimeout(() => setFeedback(null), 4000);
    }
  }

  function onFormKeyDown(e: React.KeyboardEvent) {
    if ((e.key === "Enter" && !e.shiftKey) || (e.key === "Enter" && (e.ctrlKey || e.metaKey))) {
      e.preventDefault();
      add();
    }
  }

  async function toggleDone(t: Task) {
    const next = t.status === "done" ? "open" : "done";
    setTasks((s) => s.map((x) => (x.id === t.id ? { ...x, status: next } : x)));
    try {
      await updateTask(t.id, { status: next });
      setFeedback({ type: "success", message: next === "done" ? "Tarefa concluída." : "Tarefa reaberta." });
      setTimeout(() => setFeedback(null), 3000);
    } catch {
      setTasks((s) => s.map((x) => (x.id === t.id ? { ...x, status: t.status } : x)));
      setFeedback({ type: "error", message: "Falha ao atualizar tarefa." });
      setTimeout(() => setFeedback(null), 4000);
    }
  }

  async function remove(t: Task) {
    const prev = tasks;
    setTasks((p) => p.filter((x) => x.id !== t.id));
    try {
      await deleteTask(t.id);
      setFeedback({ type: "success", message: "Tarefa excluída." });
      setTimeout(() => setFeedback(null), 3000);
    } catch {
      setTasks(prev);
      setFeedback({ type: "error", message: "Falha ao excluir tarefa." });
      setTimeout(() => setFeedback(null), 4000);
    }
  }

  function startEdit(t: Task) {
    setEditingId(t.id);
    setEditTitle(t.title);
    setEditNotes(t.notes || "");
  }

  async function saveEdit(t: Task) {
    const next = { title: editTitle.trim() || t.title, notes: editNotes.trim() || null };
    const prev = t;
    setTasks((state) => state.map((x) => (x.id === t.id ? { ...x, ...next } : x)));
    setEditingId(null);
    try {
      await updateTask(t.id, next);
      setFeedback({ type: "success", message: "Alterações salvas." });
      setTimeout(() => setFeedback(null), 3000);
    } catch {
      setTasks((state) => state.map((x) => (x.id === t.id ? prev : x)));
      setFeedback({ type: "error", message: "Falha ao salvar alterações." });
      setTimeout(() => setFeedback(null), 4000);
    }
  }

  function cancelEdit() {
    setEditingId(null);
  }

  // UI helpers
  function FilterPill({ v, label }: { v: Filter; label: string }) {
    const active = filter === v;
    return (
      <button className={active ? "btn" : "btn soft"} onClick={() => setFilter(v)} style={{ padding: "6px 10px" }}>
        {label}
      </button>
    );
  }

  function QuickDue() {
    return (
      <div style={{ display: "flex", gap: isMobile ? 4 : 6, flexWrap: "wrap" }}>
        <button 
          className="btn soft" 
          onClick={() => setDue(todayISO())}
          style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "4px 8px" : "6px 10px" }}
        >
          Hoje
        </button>
        <button 
          className="btn soft" 
          onClick={() => setDue(toISODate(new Date(Date.now() + 86400000)))}
          style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "4px 8px" : "6px 10px" }}
        >
          Amanhã
        </button>
        <button 
          className="btn soft" 
          onClick={() => setDue("")}
          style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "4px 8px" : "6px 10px" }}
        >
          Sem prazo
        </button>
      </div>
    );
  }

  function DueBadge({ due }: { due?: string | null }) {
    if (!due) return null;
    const cls = classifyDue(due);
    const text = dueLabel(due);
    const style: React.CSSProperties =
      cls === "overdue"
        ? { background: "var(--danger-soft)", color: "var(--danger)" }
        : cls === "today"
        ? { background: "var(--warn-soft)", color: "var(--warn)" }
        : { background: "var(--accent-soft)", color: "var(--accent)" };
    return (
      <span className="chip" style={style} title={text}>
        {text}
      </span>
    );
  }

  const tasksWithDue = useMemo(
    () => filtered.filter((t) => t.due_date),
    [filtered]
  );

  type CalendarCell = { date: Date; iso: string; isCurrentMonth: boolean };

  function buildMonth(year: number, monthIndex: number): CalendarCell[] {
    const first = new Date(year, monthIndex, 1);
    const startDay = first.getDay();
    const cells: CalendarCell[] = [];
    const start = new Date(year, monthIndex, 1 - startDay);
    for (let i = 0; i < 42; i++) {
      const d = new Date(start);
      d.setDate(start.getDate() + i);
      cells.push({
        date: d,
        iso: toISODate(d),
        isCurrentMonth: d.getMonth() === monthIndex,
      });
    }
    return cells;
  }

  function formatMonthYear(d: Date) {
    return d.toLocaleDateString("pt-BR", { month: "long", year: "numeric" });
  }

  const [calendarRefDate, setCalendarRefDate] = useState(new Date());
  const calendarCells = useMemo(
    () => buildMonth(calendarRefDate.getFullYear(), calendarRefDate.getMonth()),
    [calendarRefDate]
  );

  const tasksByDay = useMemo(() => {
    const map: Record<string, Task[]> = {};
    tasksWithDue.forEach((t) => {
      if (!t.due_date) return;
      const iso = t.due_date.slice(0, 10);
      if (!map[iso]) map[iso] = [];
      map[iso].push(t);
    });
    Object.values(map).forEach((list) => list.sort(byDueAsc));
    return map;
  }, [tasksWithDue]);

  function CalendarView() {
    const today = new Date();
    return (
      <div style={{ marginTop: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <button
              type="button"
              className="btn soft"
              onClick={() =>
                setCalendarRefDate((d) => new Date(d.getFullYear(), d.getMonth() - 1, 1))
              }
              style={{ padding: "4px 8px" }}
            >
              ←
            </button>
            <strong style={{ fontSize: 14 }}>{formatMonthYear(calendarRefDate)}</strong>
            <button
              type="button"
              className="btn soft"
              onClick={() =>
                setCalendarRefDate((d) => new Date(d.getFullYear(), d.getMonth() + 1, 1))
              }
              style={{ padding: "4px 8px" }}
            >
              →
            </button>
          </div>
          <button
            type="button"
            className="btn soft"
            onClick={() => setCalendarRefDate(new Date())}
            style={{ padding: "4px 10px", fontSize: 12 }}
          >
            Hoje
          </button>
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(7, 1fr)",
            gap: 4,
            fontSize: 11,
            marginBottom: 4,
            color: "var(--muted)",
          }}
        >
          {["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"].map((d) => (
            <div key={d} style={{ textAlign: "center" }}>
              {d}
            </div>
          ))}
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(7, minmax(0, 1fr))",
            gap: 4,
          }}
        >
          {calendarCells.map((cell) => {
            const key = cell.iso;
            const dayTasks = tasksByDay[key] || [];
            const isToday = isSameDay(cell.date, today);
            return (
              <div
                key={key}
                style={{
                  minHeight: 80,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: cell.isCurrentMonth ? "var(--panel)" : "var(--soft)",
                  padding: 6,
                  boxSizing: "border-box",
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    marginBottom: 4,
                  }}
                >
                  <span
                    style={{
                      fontSize: 12,
                      fontWeight: 500,
                      color: isToday ? "var(--primary-color)" : "var(--text)",
                    }}
                  >
                    {cell.date.getDate()}
                  </span>
                  {isToday && (
                    <span
                      style={{
                        fontSize: 10,
                        padding: "2px 6px",
                        borderRadius: 999,
                        background: "var(--primary-soft)",
                        color: "var(--primary-color)",
                      }}
                    >
                      Hoje
                    </span>
                  )}
                </div>
                {dayTasks.length === 0 ? (
                  <div style={{ fontSize: 11, color: "var(--muted)" }}>Sem tarefas.</div>
                ) : (
                  <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "grid", gap: 4 }}>
                    {dayTasks.slice(0, 3).map((t) => (
                      <li
                        key={t.id}
                        style={{
                          fontSize: 11,
                          padding: "3px 4px",
                          borderRadius: 4,
                          background:
                            t.status === "done" ? "var(--soft)" : "var(--accent-soft, #e0f2fe)",
                          textDecoration: t.status === "done" ? "line-through" : "none",
                          cursor: "pointer",
                        }}
                        title={t.title}
                        onClick={() => {
                          setView("list");
                          setFilter("all");
                        }}
                      >
                        {t.title}
                      </li>
                    ))}
                    {dayTasks.length > 3 && (
                      <li style={{ fontSize: 10, color: "var(--muted)" }}>
                        +{dayTasks.length - 3} tarefa(s)
                      </li>
                    )}
                  </ul>
                )}
              </div>
            );
          })}
        </div>
        {tasksWithDue.length === 0 && (
          <p style={{ marginTop: 12, fontSize: 13, color: "var(--muted)" }}>
            Nenhuma tarefa com prazo neste período.
          </p>
        )}
      </div>
    );
  }

  // Item
  function TaskItem({ t }: { t: Task }) {
    const isEditing = editingId === t.id;

    return (
      <div
        className="card"
        style={{
          padding: isMobile ? 8 : 12,
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "1fr auto",
          gap: isMobile ? 6 : 8,
          alignItems: "center",
          minHeight: isMobile ? TASK_ITEM_MIN_H - 20 : TASK_ITEM_MIN_H,
        }}
      >
        <div style={{ minWidth: 0 }}>
          {!isEditing ? (
            <>
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <input
                  type="checkbox"
                  checked={t.status === "done"}
                  onChange={() => toggleDone(t)}
                  title={t.status === "done" ? "Reabrir" : "Concluir"}
                />
                {/* título 1 linha */}
                <span
                  style={{
                    fontWeight: 600,
                    textDecoration: t.status === "done" ? "line-through" : "none",
                    opacity: t.status === "done" ? 0.7 : 1,
                    minWidth: 0,
                    overflow: "hidden",
                    display: "-webkit-box",
                    WebkitLineClamp: 1 as unknown as number,
                    WebkitBoxOrient: "vertical" as any,
                  }}
                  title={t.title}
                >
                  {t.title}
                </span>
                <DueBadge due={t.due_date} />
              </div>
              {/* notas 2 linhas */}
              {t.notes && (
                <div
                  className="small"
                  style={{
                    color: "var(--muted)",
                    marginTop: 6,
                    overflow: "hidden",
                    display: "-webkit-box",
                    WebkitLineClamp: 2 as unknown as number,
                    WebkitBoxOrient: "vertical" as any,
                  }}
                  title={t.notes}
                >
                  {t.notes}
                </div>
              )}
            </>
          ) : (
            <div style={{ display: "grid", gap: 8 }}>
              <input
                className="input"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                placeholder="Título"
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveEdit(t); }
                  if (e.key === "Escape") { e.preventDefault(); cancelEdit(); }
                }}
              />
              <textarea
                className="input"
                rows={3}
                value={editNotes}
                placeholder="Notas"
                onChange={(e) => setEditNotes(e.target.value)}
              />
            </div>
          )}
        </div>

        <div style={{ 
          display: "flex", 
          gap: isMobile ? 6 : 8, 
          flexWrap: "wrap", 
          alignContent: "center",
          justifyContent: isMobile ? "flex-start" : "flex-end",
        }}>
          {!isEditing ? (
            <>
              <button 
                className="btn soft" 
                onClick={() => startEdit(t)}
                style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "6px 10px" : "8px 12px" }}
              >
                Editar
              </button>
              <button 
                className="btn soft danger" 
                onClick={() => remove(t)}
                style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "6px 10px" : "8px 12px" }}
              >
                Excluir
              </button>
            </>
          ) : (
            <>
              <button 
                className="btn" 
                onClick={() => saveEdit(t)}
                style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "6px 10px" : "8px 12px" }}
              >
                Salvar
              </button>
              <button 
                className="btn soft" 
                onClick={cancelEdit}
                style={{ fontSize: isMobile ? 12 : 13, padding: isMobile ? "6px 10px" : "8px 12px" }}
              >
                Cancelar
              </button>
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <div style={{ 
      height: "calc(100vh - 56px)", 
      maxHeight: "calc(100vh - 56px)",
      display: "grid", 
      gridTemplateRows: "auto auto 1fr",
      overflow: "hidden",
    }}>
      {/* Topbar */}
      <div style={{ 
        borderBottom: "1px solid var(--border)", 
        background: "var(--panel)", 
        padding: isMobile ? "8px 10px" : "10px 12px", 
        display: "flex", 
        gap: isMobile ? 6 : 8, 
        alignItems: "center",
        flexWrap: isMobile ? "wrap" : "nowrap",
      }}>
        <strong style={{ fontSize: isMobile ? 14 : 16 }}>Tarefas</strong>
        <span className="chip" style={{ fontSize: isMobile ? 11 : 12 }}>Abertas: {open.length}</span>
        <span className="chip soft" style={{ fontSize: isMobile ? 11 : 12 }}>Concluídas: {done.length}</span>
        <div style={{ 
          marginLeft: isMobile ? 0 : "auto", 
          display: "flex", 
          gap: isMobile ? 4 : 6,
          flexWrap: "wrap",
          width: isMobile ? "100%" : "auto",
          marginTop: isMobile ? 4 : 0,
        }}>
          <FilterPill v="open" label="Abertas" />
          <FilterPill v="today" label="Prazo hoje" />
          <FilterPill v="overdue" label="Atrasadas" />
          <FilterPill v="all" label="Todas" />
          <FilterPill v="done" label="Concluídas" />
        </div>
        <div style={{ marginLeft: isMobile ? 0 : 8, display: "flex", gap: 4 }}>
          <button
            type="button"
            className={view === "list" ? "btn" : "btn soft"}
            onClick={() => setView("list")}
            style={{ padding: isMobile ? "4px 8px" : "4px 10px", fontSize: 12 }}
          >
            Lista
          </button>
          <button
            type="button"
            className={view === "calendar" ? "btn" : "btn soft"}
            onClick={() => setView("calendar")}
            style={{ padding: isMobile ? "4px 8px" : "4px 10px", fontSize: 12 }}
          >
            Calendário
          </button>
        </div>
      </div>

      {/* Composer */}
      <div style={{ 
        borderBottom: "1px solid var(--border)", 
        background: "var(--panel)", 
        padding: isMobile ? 8 : 12, 
        display: "grid", 
        gap: isMobile ? 6 : 8,
        overflow: "auto",
      }}>
        <div style={{ 
          display: "grid", 
          gridTemplateColumns: isMobile ? "1fr" : "1fr auto", 
          gap: isMobile ? 6 : 8 
        }}>
          <input
            ref={inputRef}
            className="input"
            placeholder={isMobile ? "Nova tarefa…" : "Adicionar tarefa… (Enter para salvar)"}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onKeyDown={onFormKeyDown}
            style={{ fontSize: isMobile ? 14 : 16 }}
          />
          <button className="btn" onClick={add} style={{ fontSize: isMobile ? 13 : 14 }}>
            {isMobile ? "+" : "Adicionar"}
          </button>
        </div>
        <div style={{ 
          display: "flex", 
          gap: isMobile ? 6 : 10, 
          alignItems: "center", 
          flexWrap: "wrap" 
        }}>
          <input 
            className="input" 
            type="date" 
            value={due} 
            onChange={(e) => setDue(e.target.value)} 
            style={{ 
              width: isMobile ? "100%" : 180,
              fontSize: isMobile ? 13 : 14,
            }} 
          />
          <QuickDue />
          <button 
            className="btn soft" 
            onClick={() => setShowNotes((s) => !s)}
            style={{ fontSize: isMobile ? 12 : 14 }}
          >
            {showNotes ? (isMobile ? "Ocultar" : "Esconder notas") : (isMobile ? "Notas" : "Adicionar notas")}
          </button>
          {showNotes && (
            <input
              className="input"
              placeholder="Notas (opcional)"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              onKeyDown={onFormKeyDown}
              style={{ 
                minWidth: isMobile ? "100%" : 260, 
                flex: 1,
                fontSize: isMobile ? 13 : 14,
              }}
            />
          )}
        </div>
      </div>

      {/* Lista (altura uniforme) */}
      <div
        style={{
          padding: isMobile ? 8 : 12,
          overflow: "auto",
          display: "grid",
          gap: isMobile ? 6 : 8,
          alignContent: "start",
          gridAutoRows: `minmax(${isMobile ? TASK_ITEM_MIN_H - 20 : TASK_ITEM_MIN_H}px, auto)`,
        }}
      >
        {feedback && (
          <div
            role="alert"
            style={{
              padding: "10px 14px",
              borderRadius: 10,
              fontSize: 13,
              background: feedback.type === "success" ? "var(--primary-soft)" : "var(--danger-soft)",
              color: feedback.type === "success" ? "var(--primary-color)" : "var(--danger)",
              border: `1px solid ${feedback.type === "success" ? "var(--primary-color)" : "var(--danger)"}`,
            }}
          >
            {feedback.message}
          </div>
        )}
        {view === "calendar" ? (
          <CalendarView />
        ) : !loading && filtered.length === 0 ? (
          <div className="card" style={{ padding: 20, textAlign: "center", color: "var(--muted)" }}>
            <div style={{ fontWeight: 600, marginBottom: 6, color: "var(--text)" }}>
              {filter === "all" ? "Nenhuma tarefa ainda." : "Nada neste filtro"}
            </div>
            <div className="small">
              {filter === "all"
                ? "Crie uma nova tarefa para começar."
                : "Altere o filtro ou crie uma nova tarefa."}
            </div>
          </div>
        ) : (
          !loading && filtered.map((t) => <TaskItem key={t.id} t={t} />)
        )}
      </div>
    </div>
  );
}
