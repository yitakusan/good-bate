// ============================================================
// SHARED MODULE
//
// [用途] 员工界面线性图标 (24x24, 跟随文字颜色), 供侧栏, 底栏和各页面使用
// [代码索引] docs/CODE_INDEX.md#shared-modules
// ============================================================

const PATHS = {
  home: "M4 11.2 12 4.5l8 6.7M6 9.8V19h12V9.8M10 19v-5h4v5",
  scrape: "M12 4v10m0 0-3.8-3.8M12 14l3.8-3.8M5 16v3.5h14V16",
  "retailer-cart": "M3.5 5h2.3l2 10.2h9.6l2-7.4H6.6M9.2 19.4h.01M16.4 19.4h.01",
  orders: "M7 4h10v16l-2.5-1.7L12 20l-2.5-1.7L7 20zM10 8.5h4M10 12h4",
  arrival: "M4 8V5h3M20 8V5h-3M4 16v3h3M20 16v3h-3M8 9v6M11 9v6M13.5 9v6M16 9v6",
  inbound: "M13 5h6v14h-6M4 12h10m0 0-3.4-3.4M14 12l-3.4 3.4",
  inventory: "M4 20V9l8-4.5L20 9v11M8 20v-7h8v7M8 16.5h8",
  packing: "M4.5 8 12 4.5 19.5 8v8.4L12 20l-7.5-3.6zM4.5 8l7.5 3.6L19.5 8M12 11.6V20",
  outbound: "M3 6.5h10.5v9.8H3zM13.5 10h4l3.5 3.2v3.1h-7.5M7 18.4h.01M17 18.4h.01",
  requests: "M5 5h14v10.5h-7.5L8 19v-3.5H5zM8.5 9h7M8.5 12h4.5",
  finance: "M5 19V5m0 14h14M9 15.5v-4M13 15.5V8M17 15.5v-6",
  reports: "M12 4.5v7.5h7.5A7.5 7.5 0 1 1 12 4.5zM15 4.9A7.5 7.5 0 0 1 19.1 9H15z",
  logs: "M12 7.5V12l3 2M4.6 12a7.4 7.4 0 1 0 2.2-5.3L4.5 9M4.5 5v4h4",
  users: "M12 11.5a3.4 3.4 0 1 0 0-6.8 3.4 3.4 0 0 0 0 6.8zM5.5 19.3c.6-3.4 3.2-5.2 6.5-5.2s5.9 1.8 6.5 5.2",
  search: "M10.8 17a6.2 6.2 0 1 0 0-12.4 6.2 6.2 0 0 0 0 12.4zM15.4 15.4 19.5 19.5",
  menu: "M4.5 7h15M4.5 12h15M4.5 17h15",
  close: "m6 6 12 12M18 6 6 18",
  plus: "M12 5v14M5 12h14",
  chevron: "m9.5 6 6 6-6 6",
  back: "m14.5 6-6 6 6 6",
  undo: "M8.5 5 4.5 9l4 4M4.5 9h9.3a5 5 0 0 1 0 10H8.5",
} as const;

export type IconName = keyof typeof PATHS;

export default function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
