// ============================================================
// FEATURE: CUSTOMER_PORTAL
//
// [功能] 客户个人门户（路由 /me）
// [用途] 看自己提交的订单和处理进度
//
// [页面]
// frontend/src/MePage.tsx
//
// [前端 API]
// frontend/src/api.ts → fetchMe / fetchMyOrderRequests
//
// [后端接口]
// GET  /api/auth/me
// GET  /api/me/order-requests
//
// [后端] backend/app/services/order_requests.py
// [数据库] order_requests, users, sessions
// [代码索引] docs/CODE_INDEX.md#feature-customer_portal
// ============================================================
import { useEffect, useState } from "react";

import AuthPanel from "./AuthPanel";
import {
  AuthUser,
  OrderRequestPublic,
  fetchMe,
  fetchMyOrderRequests,
} from "./api";

function errorText(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}

function formatYen(value: number) {
  return `¥${value.toLocaleString("ja-JP")}`;
}

export default function MePage() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [requests, setRequests] = useState<OrderRequestPublic[]>([]);
  const [listError, setListError] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  async function refreshUser() {
    try {
      const me = await fetchMe();
      setUser(me);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }

  async function loadRequests(filter = statusFilter) {
    setListError("");
    try {
      setRequests(await fetchMyOrderRequests(filter || undefined));
    } catch (err) {
      setListError(errorText(err));
    }
  }

  useEffect(() => {
    void refreshUser();
  }, []);

  useEffect(() => {
    if (user) void loadRequests();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user]);

  if (loading) {
    return (
      <div className="apply-page">
        <p className="muted">加载中…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="apply-page">
        <header className="apply-hero">
          <div className="apply-hero-main">
            <p className="apply-brand">Stockgood</p>
            <h1>我的订单</h1>
            <p className="apply-lead">登录后看自己的订单和进度。</p>
          </div>
          <div className="apply-account">
            <a className="apply-account-link" href="/apply">
              去下单
            </a>
          </div>
        </header>
        <AuthPanel
          title="客户登录"
          allowRegister
          onSuccess={(u) => {
            setUser(u);
          }}
        />
      </div>
    );
  }

  return (
    <div className="apply-page">
      <header className="apply-hero">
        <div className="apply-hero-main">
          <p className="apply-brand">Stockgood</p>
          <h1>我的订单</h1>
          <p className="apply-lead">
            {user.display_name || user.email} · {user.email}
          </p>
        </div>
        <div className="apply-account">
          <a className="apply-account-link" href="/apply">
            去下单
          </a>
        </div>
      </header>

      <section className="apply-panel">
        <div className="apply-list-head">
          <h2>进度</h2>
          <div className="toolbar apply-list-toolbar">
            <select
              aria-label="状态"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                void loadRequests(e.target.value);
              }}
            >
              <option value="">全部状态</option>
              <option value="submitted">已提交</option>
              <option value="ordered">已下单</option>
              <option value="rejected">已拒绝</option>
            </select>
            <button type="button" className="btn" onClick={() => void loadRequests()}>
              刷新
            </button>
          </div>
        </div>
        {listError ? <p className="error">{listError}</p> : null}
        {requests.length === 0 ? (
          <p className="muted">这里还没有订单。</p>
        ) : (
          <ul className="request-list">
            {requests.map((req) => (
              <li key={req.request_code} className="request-card">
                <div className="request-title">
                  <span className="muted">{req.account_order_no || req.request_code}</span>
                  <span className={`pill status-${req.status}`}>{req.status_label}</span>
                </div>
                <strong className="request-name">{req.name}</strong>
                <div className="request-facts">
                  <span>{req.qty} 件</span>
                  <span>{req.amount != null ? formatYen(req.amount) : "没标价"}</span>
                  {req.shop ? <span className="muted">{req.shop}</span> : null}
                </div>
                {req.shop_order_ref ? (
                  <div className="muted">店铺订单号 {req.shop_order_ref}</div>
                ) : null}
                {req.reject_reason ? (
                  <div className="error">拒绝：{req.reject_reason}</div>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
