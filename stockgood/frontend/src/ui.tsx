// ============================================================
// SHARED MODULE
//
// [用途] 员工页面共用的小组件
//   Menu       不常用的操作收进一个按钮 (导出, 更多)
//   ActionBar  勾选后才出现的操作条, 贴在屏幕底部
//   MonthPicker 上个月 / 月份 / 下个月
// [代码索引] docs/CODE_INDEX.md#shared-modules
// ============================================================
import { useEffect, useRef, useState, type ReactNode } from "react";

import Icon from "./icons";

export function Menu({ label, disabled, children }: {
  label: string;
  disabled?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      trigger.current?.focus();
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="menu" ref={root}>
      <button
        ref={trigger}
        type="button"
        className="btn menu-trigger"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((value) => !value)}
      >
        {label}
        <Icon name="chevron" size={15} />
      </button>
      {open && (
        // 点了任意一项就收起
        <div className="menu-list" onClick={(event) => {
          if ((event.target as HTMLElement).closest("button")) setOpen(false);
        }}>
          {children}
        </div>
      )}
    </div>
  );
}

export function ActionBar({ show, label, onClear, children }: {
  show: boolean;
  label: ReactNode;
  onClear: () => void;
  children: ReactNode;
}) {
  if (!show) return null;
  return (
    <div className="action-bar" role="region" aria-label="对勾选内容的操作">
      <strong>{label}</strong>
      <button type="button" className="action-bar-clear" onClick={onClear}>清空勾选</button>
      <div className="action-bar-actions">{children}</div>
    </div>
  );
}

function shiftMonth(value: string, step: number) {
  const [year, month] = value.split("-").map(Number);
  const next = new Date(year, month - 1 + step, 1);
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}`;
}

export function MonthPicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <div className="month-picker" role="group" aria-label="月份">
      <button type="button" className="btn" aria-label="上个月" onClick={() => onChange(shiftMonth(value, -1))}>
        <Icon name="back" size={16} />
      </button>
      <input
        type="month"
        aria-label="选择月份"
        value={value}
        onChange={(event) => event.target.value && onChange(event.target.value)}
      />
      <button type="button" className="btn" aria-label="下个月" onClick={() => onChange(shiftMonth(value, 1))}>
        <Icon name="chevron" size={16} />
      </button>
    </div>
  );
}
