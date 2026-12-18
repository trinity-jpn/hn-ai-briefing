#!/usr/bin/env python3
"""Render curated Hacker News archive digests and Weekly Conclusion into a standalone iOS-style HTML UI.

Supports:
- Up to 7 days of dated archives from data/archive/YYYY-MM-DD/{ai,world,japan}.json (newest-first)
- Graceful fallback to single-day --input / --world-input / --japan-input if archive directory is absent or empty
- Weekly Conclusion view from the latest JSON in data/weekly/*.json
- Compact client-side rendering from a single sanitized JSON payload (<script id="briefing-data">)
- Exact per-date localStorage read-progress parity (hn_ai_briefing_read_<date> / hn_world_briefing_read_<date> / hn_japan_briefing_read_<date>)

Designed strictly for Antigravity Generative UI (standalone side-pane artifact):
- Uses ONLY the allowlisted Antigravity Tailwind script and inline SVGs.
- Uses ONLY Antigravity semantic CSS variables + color-mix() (no :root overrides, no hardcoded palette colors).
- Minimum 12px (text-xs) text, responsive from 300px-360px side pane to wide desktop.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


ALLOWLISTED_TAILWIND_SRC = "https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"
STANDALONE_TAILWIND_SRC = "https://cdn.tailwindcss.com"

# Private GitHub Gist auto-sync client (standalone build only; never emitted in the side-pane build).
# Plain (non-f) string: JS braces are literal. Token lives only in the browser's localStorage.
STANDALONE_GIST_JS = r"""
      // Private GitHub Gist Cloud Sync (standalone only)
      (function initGistSync() {
        var GIST_FILENAME = "hn-ai-briefing-read-state.json";
        var TOKEN_KEY = "hn_briefing_gist_token";
        var GIST_ID_KEY = "hn_briefing_gist_id";
        var LAST_SYNC_KEY = "hn_briefing_gist_last_synced";
        var API = "https://api.github.com";

        var syncBtn = document.getElementById("gist-sync-btn");
        var syncLabel = document.getElementById("gist-sync-label");
        var syncDot = document.getElementById("gist-sync-dot");
        var modal = document.getElementById("gist-sync-modal");
        var backdrop = document.getElementById("gist-sync-backdrop");
        var closeBtn = document.getElementById("gist-sync-close-btn");
        var tokenInput = document.getElementById("gist-token-input");
        var connectBtn = document.getElementById("gist-connect-btn");
        var connectPanel = document.getElementById("gist-connect-panel");
        var connectedPanel = document.getElementById("gist-connected-panel");
        var lastSyncedEl = document.getElementById("gist-last-synced");
        var syncNowBtn = document.getElementById("gist-sync-now-btn");
        var disconnectBtn = document.getElementById("gist-disconnect-btn");
        var feedback = document.getElementById("gist-sync-feedback");
        if (!syncBtn || !modal) return;

        var pending = [];
        var flushTimer = null;
        var flushing = false;
        var lastPullAt = 0;
        var pulling = false;
        var syncState = "idle";
        var lastFeedbackKind = "info";
        var lastFeedbackKey = "";
        var lastFeedbackVars = null;

        function lsGet(k) { try { return window.localStorage.getItem(k); } catch (_) { return null; } }
        function lsSet(k, v) { try { window.localStorage.setItem(k, v); } catch (_) {} }
        function lsDel(k) { try { window.localStorage.removeItem(k); } catch (_) {} }
        function getToken() { return lsGet(TOKEN_KEY) || ""; }
        function isConnected() { return Boolean(getToken()); }

        function ghError(status, message) {
          var err = new Error(message || ("GitHub error " + status));
          err.status = status;
          return err;
        }

        function headers(token, withBody) {
          var h = {
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"
          };
          if (withBody) h["Content-Type"] = "application/json";
          return h;
        }

        function friendlyError(err) {
          if (err && (err.status === 401 || err.status === 403)) {
            return { state: "error", key: "gistErrAuth", vars: { status: err.status } };
          }
          if (err && err.status) {
            return { state: "error", key: "gistErrHttp", vars: { status: err.status } };
          }
          return { state: "offline", key: "gistErrOffline", vars: null };
        }

        function setFeedback(kind, keyOrText, vars, isKey) {
          if (!feedback) return;
          lastFeedbackKind = kind;
          if (isKey) {
            lastFeedbackKey = keyOrText || "";
            lastFeedbackVars = vars || null;
          } else {
            lastFeedbackKey = "";
            lastFeedbackVars = null;
          }
          feedback.className = "gist-feedback-" + kind + " text-xs leading-snug";
          feedback.textContent = isKey ? (keyOrText ? t(keyOrText, vars) : "") : (keyOrText || "");
        }

        function formatLast() {
          var v = lsGet(LAST_SYNC_KEY);
          if (!v) return t("gistNever");
          var d = new Date(v);
          if (isNaN(d.getTime())) return t("gistNever");
          try { return d.toLocaleString(activeLang === "ja" ? "ja-JP" : "en-US"); } catch (_) { return v; }
        }

        function setState(state, messageKey, messageVars) {
          syncState = state;
          var connected = isConnected();
          var label = t("gistSync");
          if (connected) {
            if (state === "syncing") label = t("gistSyncing");
            else if (state === "error" || state === "offline") label = t("gistSyncError");
            else label = t("gistSynced");
          }
          if (syncLabel) syncLabel.textContent = label;
          if (syncDot) {
            if (connected) {
              syncDot.classList.remove("hidden");
              var color = "var(--success)";
              if (state === "error") color = "var(--error)";
              else if (state === "offline") color = "var(--warning)";
              else if (state === "syncing") color = "var(--primary)";
              syncDot.style.backgroundColor = color;
            } else {
              syncDot.classList.add("hidden");
            }
          }
          if (connectPanel) connectPanel.classList.toggle("hidden", connected);
          if (connectedPanel) connectedPanel.classList.toggle("hidden", !connected);
          if (lastSyncedEl) lastSyncedEl.textContent = formatLast();
          if (connected && storageStatusText) {
            if (state === "synced" || state === "idle") {
              storageStatusText.textContent = t("gistStorageSynced");
            } else if (state === "syncing") {
              storageStatusText.textContent = t("gistStorageSyncing");
            } else {
              storageStatusText.textContent = t("gistStoragePaused");
            }
          } else if (!connected) {
            updateStorageStatusUI();
          }
          if (messageKey !== undefined) {
            var kind = state === "synced" ? "ok" : state === "error" ? "error" : state === "offline" ? "warn" : "info";
            setFeedback(kind, messageKey, messageVars, true);
          }
        }

        function markSynced() {
          lsSet(LAST_SYNC_KEY, new Date().toISOString());
        }

        function currentByKey() {
          var out = {};
          Object.keys(readSetsByStorageKey).sort().forEach(function (k) {
            var s = readSetsByStorageKey[k];
            if (s && s.size > 0) out[k] = Array.from(s);
          });
          return out;
        }

        function sanitizeRemote(obj) {
          var out = {};
          var src = obj && typeof obj === "object" ? (obj.by_storage_key && typeof obj.by_storage_key === "object" ? obj.by_storage_key : {}) : {};
          Object.keys(src).forEach(function (k) {
            if (!Array.isArray(src[k])) return;
            var seen = {};
            var list = [];
            src[k].forEach(function (id) {
              var s = id === null || id === undefined ? "" : String(id).trim();
              if (s && !seen[s]) { seen[s] = true; list.push(s); }
            });
            if (list.length) out[k] = list;
          });
          return out;
        }

        function buildContent(byKey) {
          return JSON.stringify({ updated_at: new Date().toISOString(), by_storage_key: byKey }, null, 2);
        }

        function applyDelta(byKey, d) {
          if (d.op === "clear") {
            delete byKey[d.key];
            return;
          }
          var list = byKey[d.key] ? byKey[d.key].slice() : [];
          var idx = list.indexOf(d.id);
          if (d.op === "add" && idx === -1) list.push(d.id);
          if (d.op === "remove" && idx !== -1) list.splice(idx, 1);
          if (list.length) byKey[d.key] = list; else delete byKey[d.key];
        }

        function request(url, opts) {
          return fetch(url, opts).then(function (res) {
            if (!res.ok) throw ghError(res.status);
            return res.json();
          });
        }

        function ensureGistId(token) {
          var cached = lsGet(GIST_ID_KEY);
          if (cached) return Promise.resolve(cached);
          return request(API + "/gists?per_page=100", { headers: headers(token, false), cache: "no-store" }).then(function (list) {
            var found = null;
            if (Array.isArray(list)) {
              for (var i = 0; i < list.length; i += 1) {
                if (list[i] && list[i].files && list[i].files[GIST_FILENAME]) { found = list[i]; break; }
              }
            }
            if (found && found.id) {
              lsSet(GIST_ID_KEY, found.id);
              return found.id;
            }
            var files = {};
            files[GIST_FILENAME] = { content: buildContent(currentByKey()) };
            return request(API + "/gists", {
              method: "POST",
              headers: headers(token, true),
              body: JSON.stringify({ description: "HN AI Briefing cross-device read state", public: false, files: files })
            }).then(function (created) {
              lsSet(GIST_ID_KEY, created.id);
              return created.id;
            });
          });
        }

        function fetchRemote(token, retried) {
          return ensureGistId(token).then(function (id) {
            return fetch(API + "/gists/" + id, { headers: headers(token, false), cache: "no-store" }).then(function (res) {
              if (res.status === 404 && !retried) {
                lsDel(GIST_ID_KEY);
                return fetchRemote(token, true);
              }
              if (!res.ok) throw ghError(res.status);
              return res.json().then(function (gist) {
                var f = gist && gist.files ? gist.files[GIST_FILENAME] : null;
                var parsed = {};
                if (f && typeof f.content === "string" && f.content.trim()) {
                  try { parsed = JSON.parse(f.content); } catch (_) { parsed = {}; }
                }
                return { id: id, byKey: sanitizeRemote(parsed) };
              });
            });
          });
        }

        function replaceLocal(byKey) {
          var keys = {};
          Object.keys(readSetsByStorageKey).forEach(function (k) { keys[k] = true; });
          Object.keys(byKey).forEach(function (k) { keys[k] = true; });
          Object.keys(keys).forEach(function (k) {
            var set = getReadSet(k);
            set.clear();
            (byKey[k] || []).forEach(function (id) { set.add(String(id)); });
            saveReadSet(k);
          });
        }

        function pullFromGist(firstSync) {
          var token = getToken();
          if (!token || pulling) return Promise.resolve();
          pulling = true;
          lastPullAt = Date.now();
          setState("syncing", "gistSyncing");
          return fetchRemote(token, false).then(function (remote) {
            var merged = {};
            Object.keys(remote.byKey).forEach(function (k) { merged[k] = remote.byKey[k].slice(); });
            if (firstSync) {
              // First connect on this device: keep local-only marks by pushing them up.
              var local = currentByKey();
              Object.keys(local).forEach(function (k) {
                local[k].forEach(function (id) {
                  var d = { key: k, op: "add", id: id };
                  applyDelta(merged, d);
                  if ((remote.byKey[k] || []).indexOf(id) === -1) pending.push(d);
                });
              });
            }
            // Preserve unsent local deltas on top of the remote source of truth.
            pending.forEach(function (d) { applyDelta(merged, d); });
            replaceLocal(merged);
            updateProgressUI();
            applyFilters();
            renderDateMenu();
            markSynced();
            setState("synced", "gistSyncedNow");
            if (pending.length) scheduleFlush(0);
          }).catch(function (err) {
            var fe = friendlyError(err);
            setState(fe.state, fe.key, fe.vars);
          }).then(function () { pulling = false; });
        }

        function flushNow() {
          var token = getToken();
          if (!token || !pending.length) return Promise.resolve();
          if (flushing) return Promise.resolve();
          flushing = true;
          var batch = pending.splice(0, pending.length);
          setState("syncing", "gistSyncing");
          return fetchRemote(token, false).then(function (remote) {
            var byKey = remote.byKey;
            batch.forEach(function (d) { applyDelta(byKey, d); });
            var files = {};
            files[GIST_FILENAME] = { content: buildContent(byKey) };
            return request(API + "/gists/" + remote.id, {
              method: "PATCH",
              headers: headers(token, true),
              body: JSON.stringify({ files: files })
            });
          }).then(function () {
            markSynced();
            setState("synced", "gistSyncedNow");
          }).catch(function (err) {
            pending = batch.concat(pending);
            var fe = friendlyError(err);
            setState(fe.state, fe.key, fe.vars);
          }).then(function () {
            flushing = false;
            if (pending.length && (syncState === "synced" || syncState === "syncing")) scheduleFlush(0);
          });
        }

        function scheduleFlush(delay) {
          if (flushTimer) window.clearTimeout(flushTimer);
          flushTimer = window.setTimeout(function () {
            flushTimer = null;
            flushNow();
          }, delay);
        }

        // Called by mark-read / reset handlers after local UI + localStorage are already updated.
        window.queueGistDelta = function (storageKey, op, storyId) {
          if (!isConnected()) return;
          pending.push({ key: storageKey, op: op, id: storyId === null || storyId === undefined ? null : String(storyId) });
          scheduleFlush(500);
        };

        function openModal() {
          setState(syncState);
          modal.classList.remove("hidden");
          window.setTimeout(function () {
            var target = isConnected() ? syncNowBtn : tokenInput;
            if (target) target.focus();
          }, 0);
        }

        function closeModal() {
          modal.classList.add("hidden");
          if (syncBtn) syncBtn.focus();
        }

        syncBtn.addEventListener("click", openModal);
        if (closeBtn) closeBtn.addEventListener("click", closeModal);
        if (backdrop) backdrop.addEventListener("click", closeModal);
        document.addEventListener("keydown", function (event) {
          if (event.key === "Escape" && !modal.classList.contains("hidden")) closeModal();
        });

        if (connectBtn) {
          connectBtn.addEventListener("click", function () {
            var token = tokenInput ? tokenInput.value.trim() : "";
            if (!token) {
              setFeedback("warn", "gistPasteToken", null, true);
              return;
            }
            lsSet(TOKEN_KEY, token);
            lsDel(GIST_ID_KEY);
            if (tokenInput) tokenInput.value = "";
            connectBtn.disabled = true;
            pullFromGist(true).then(function () {
              connectBtn.disabled = false;
              if (syncState === "error" && lsGet(TOKEN_KEY) === token) {
                // Bad token: do not keep it around.
                lsDel(TOKEN_KEY);
                lsDel(GIST_ID_KEY);
                var keepKey = lastFeedbackKey;
                var keepVars = lastFeedbackVars;
                var keepMsg = feedback ? feedback.textContent : "";
                setState("idle");
                if (keepKey) setFeedback("error", keepKey, keepVars, true);
                else setFeedback("error", keepMsg, null, false);
              }
            });
          });
        }
        if (tokenInput) {
          tokenInput.addEventListener("keydown", function (event) {
            if (event.key === "Enter" && connectBtn) connectBtn.click();
          });
        }
        if (syncNowBtn) {
          syncNowBtn.addEventListener("click", function () {
            var p = pending.length ? flushNow() : Promise.resolve();
            p.then(function () { return pullFromGist(false); });
          });
        }
        if (disconnectBtn) {
          disconnectBtn.addEventListener("click", function () {
            lsDel(TOKEN_KEY);
            lsDel(GIST_ID_KEY);
            lsDel(LAST_SYNC_KEY);
            pending = [];
            if (flushTimer) { window.clearTimeout(flushTimer); flushTimer = null; }
            setState("idle", "gistDisconnected");
          });
        }

        document.addEventListener("visibilitychange", function () {
          if (document.visibilityState !== "visible" || !isConnected()) return;
          if (Date.now() - lastPullAt < 15000) return;
          if (pending.length) { flushNow().then(function () { return pullFromGist(false); }); }
          else pullFromGist(false);
        });

        refreshGistUI = function () {
          setState(syncState);
          if (lastFeedbackKey) {
            setFeedback(lastFeedbackKind, lastFeedbackKey, lastFeedbackVars, true);
          }
        };

        setState("idle");
        if (isConnected()) pullFromGist(false);
      })();
"""
DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Crisp inline SVGs used in static chrome and shared JS templates (no external icon CDNs)
SVG_FLAME = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">'
    '<path fill-rule="evenodd" d="M12.395 2.553a1 1 0 00-1.45-.385c-.345.23-.614.558-.822.88-.214.33-.403.713-.57 1.116-.334.804-.614 1.768-.84 2.734a31.365 31.365 0 00-.613 3.58 2.64 2.64 0 01-.945-1.067c-.328-.68-.398-1.534-.398-2.654A1 1 0 005.05 6.05 6.981 6.981 0 003 11a7 7 0 1011.95-4.95c-.592-.591-.98-.985-1.348-1.467-.363-.476-.724-1.063-1.207-2.03zM12.12 15.12A3 3 0 017 13s.879.5 2.5.5c0-1 .5-4 1.25-4.5.5 1 .786 1.293 1.371 1.879A2.99 2.99 0 0113 13a2.99 2.99 0 01-.879 2.121z" clip-rule="evenodd"/>'
    "</svg>"
)

SVG_RISING = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M3.5 13.5l4.5-4.5 3 3 5.5-5.5M12.5 6.5h4v4"/>'
    "</svg>"
)

SVG_GRADUATION = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">'
    '<path d="M10.394 2.08a1 1 0 00-.788 0l-7 3a1 1 0 000 1.84L5.25 8.051a.999.999 0 01.356-.257l4-1.714a1 1 0 11.788 1.838L7.667 9.088l1.94.831a1 1 0 00.787 0l7-3a1 1 0 000-1.838l-7-3zM3.31 9.397L5 10.12v4.102a8.969 8.969 0 00-1.05-.174 1 1 0 01-.89-.89 11.115 11.115 0 01.25-3.762zM9.3 16.573A9.026 9.026 0 007 14.935v-3.957l1.818.78a3 3 0 002.364 0l5.508-2.361a11.026 11.026 0 01.25 3.762 1 1 0 01-.89.89 8.968 8.968 0 00-5.35 2.524 1 1 0 01-1.4 0z"/>'
    "</svg>"
)

SVG_SPARKLE = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">'
    '<path d="M9.049 2.927c.3-.921 1.603-.921 1.902 0l1.07 3.292a1 1 0 00.95.69h3.462c.969 0 1.371 1.24.588 1.81l-2.8 2.034a1 1 0 00-.364 1.118l1.07 3.292c.3.921-.755 1.688-1.54 1.118l-2.8-2.034a1 1 0 00-1.175 0l-2.8 2.034c-.784.57-1.838-.197-1.539-1.118l1.07-3.292a1 1 0 00-.364-1.118L2.98 8.72c-.783-.57-.38-1.81.588-1.81h3.461a1 1 0 00.951-.69l1.07-3.292z"/>'
    "</svg>"
)

SVG_PULSE = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M2.5 10.5h3l2-5.5 3.5 10 2-4.5h4.5"/>'
    "</svg>"
)

SVG_ARROW_UP = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">'
    '<path fill-rule="evenodd" d="M10 3a.75.75 0 01.55.24l3.25 3.5a.75.75 0 11-1.1 1.02L10.75 5.66v10.59a.75.75 0 01-1.5 0V5.66L7.3 7.76a.75.75 0 01-1.1-1.02l3.25-3.5A.75.75 0 0110 3z" clip-rule="evenodd"/>'
    "</svg>"
)

SVG_CHAT = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M4.5 5.5h11a1.5 1.5 0 011.5 1.5v6a1.5 1.5 0 01-1.5 1.5H9l-3.5 2.5V14.5h-1A1.5 1.5 0 013 13V7a1.5 1.5 0 011.5-1.5z"/>'
    "</svg>"
)

SVG_CLOCK = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="10" cy="10" r="7"/>'
    '<path d="M10 6.5V10l2.5 1.5"/>'
    "</svg>"
)

SVG_GLOBE = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="10" cy="10" r="7"/>'
    '<path d="M3.2 10h13.6M10 3a10.5 10.5 0 010 14M10 3a10.5 10.5 0 000 14"/>'
    "</svg>"
)

SVG_CALENDAR = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="3" y="4.5" width="14" height="12.5" rx="2.5"/>'
    '<path d="M3 8.5h14M6.5 2.8v3M13.5 2.8v3"/>'
    "</svg>"
)

SVG_DATE_CHEVRON = (
    '<svg class="date-chevron-icon w-3.5 h-3.5 shrink-0 transition-transform duration-200" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5.5 7.5L10 12l4.5-4.5"/>'
    "</svg>"
)

SVG_CHEVRON = (
    '<svg class="chevron-icon w-4 h-4 shrink-0 transition-transform duration-200" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5.5 7.5L10 12l4.5-4.5"/>'
    "</svg>"
)

SVG_EXTERNAL = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M11 4h5v5M16 4l-7 7M14 11.5V15a1.5 1.5 0 01-1.5 1.5H5A1.5 1.5 0 013.5 15V7.5A1.5 1.5 0 015 6h3.5"/>'
    "</svg>"
)

SVG_CHECK = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M4.5 10.5l3.5 3.5 7.5-8"/>'
    "</svg>"
)

SVG_MENU_CHEVRON = (
    '<svg class="feed-chevron-icon w-4 h-4 shrink-0 transition-transform duration-200" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5.5 7.5L10 12l4.5-4.5"/>'
    "</svg>"
)

SVG_MENU_CHECK = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M4.5 10.5l3.5 3.5 7.5-8"/>'
    "</svg>"
)

SVG_COMPASS = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<circle cx="10" cy="10" r="7"/>'
    '<polygon points="12.8 7.2 11.2 11.2 7.2 12.8 8.8 8.8 12.8 7.2" fill="currentColor" stroke="none"/>'
    "</svg>"
)

SVG_AI_SPARK = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">'
    '<path d="M10 2.25l1.65 4.6 4.6 1.65-4.6 1.65L10 14.75l-1.65-4.6-4.6-1.65 4.6-1.65L10 2.25zM15.25 12.5l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7.7-1.8z"/>'
    "</svg>"
)

SVG_WEEKLY = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="3" y="3.5" width="14" height="13" rx="2.5"/>'
    '<path d="M6.5 7.5h7M6.5 10.5h7M6.5 13.5h4.5"/>'
    "</svg>"
)

SVG_BOOK = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M3.5 4.5A2 2 0 015.5 3H10v13H5.5a2 2 0 00-2 1.5v-13zM16.5 4.5A2 2 0 0014.5 3H10v13h4.5a2 2 0 012 1.5v-13z"/>'
    "</svg>"
)

SVG_USERS = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M7.5 9.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5zM13.5 10.5a2 2 0 100-4 2 2 0 000 4zM3 16c.4-2.2 2.2-3.5 4.5-3.5s4.1 1.3 4.5 3.5M12.5 13c1.8.2 3.2 1.2 3.5 3"/>'
    "</svg>"
)

SVG_ARROW_RIGHT = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M4.5 10h11M11 5.5L15.5 10 11 14.5"/>'
    "</svg>"
)

SVG_ARROW_LEFT = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M15.5 10h-11M9 5.5L4.5 10 9 14.5"/>'
    "</svg>"
)

SVG_CLOSE = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/>'
    "</svg>"
)

SVG_LAYERS = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M10 3.5l7 3.5-7 3.5-7-3.5 7-3.5zM3 10.5l7 3.5 7-3.5M3 14l7 3.5 7-3.5"/>'
    "</svg>"
)

SVG_LIGHTBULB = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M7.5 14.5h5M8.2 17h3.6M10 3a4.5 4.5 0 00-2.6 8.15c.55.4.85.95.95 1.6h3.3c.1-.65.4-1.2.95-1.6A4.5 4.5 0 0010 3z"/>'
    "</svg>"
)

SVG_BOOKMARK = (
    '<svg class="w-4 h-4 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M5.5 3.5h9a1 1 0 011 1v12.5L10 13.75 4.5 17V4.5a1 1 0 011-1z"/>'
    "</svg>"
)

SVG_COPY = (
    '<svg class="w-3.5 h-3.5 shrink-0" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<rect x="7" y="7" width="9.5" height="9.5" rx="2"/>'
    '<path d="M5 13H4.5A1.5 1.5 0 013 11.5v-7A1.5 1.5 0 014.5 3h7A1.5 1.5 0 0113 4.5V5"/>'
    "</svg>"
)


def esc(value: Any) -> str:
    """Safely HTML-escape any value for text or attribute output."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def safe_http_url(url: Any, fallback: str = "#") -> str:
    """Allow only http(s) URLs; otherwise return fallback."""
    if not isinstance(url, str):
        return fallback
    cleaned = url.strip()
    if not cleaned:
        return fallback
    parsed = urlparse(cleaned)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return cleaned
    return fallback


def extract_domain(url: str, provided_domain: Any) -> str:
    """Return a clean display domain."""
    if isinstance(provided_domain, str) and provided_domain.strip():
        return provided_domain.strip()
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or "news.ycombinator.com"


def format_generated_at(iso_ts: Any) -> str:
    """Format ISO-8601 timestamp into a concise human-readable footer label."""
    if not isinstance(iso_ts, str) or not iso_ts.strip():
        return ""
    raw = iso_ts.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        tz = dt.tzname() or "UTC"
        return f"{dt.strftime('%b %d, %Y · %H:%M')} {tz}"
    except ValueError:
        return raw


def safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def format_date_labels(date_slug: str, provided_display: Any = None) -> tuple[str, str]:
    """Return (display_date, short_date) cleanly on all platforms including Windows."""
    display = str(provided_display).strip() if isinstance(provided_display, str) and provided_display.strip() else ""
    short = ""
    if DATE_DIR_RE.match(date_slug):
        try:
            dt = datetime.strptime(date_slug, "%Y-%m-%d")
            if not display:
                display = f"{dt.strftime('%A, %B')} {dt.day}"
            short = f"{dt.strftime('%b')} {dt.day}"
        except ValueError:
            pass
    if not display:
        display = date_slug
    if not short:
        short = display
    return display, short


def compact_date_range(date_range: str) -> str:
    """Create a concise range pill label (e.g. 'Dec 11 – Dec 13, 2026' -> 'Dec 11 – Dec 13')."""
    cleaned = date_range.strip()
    if not cleaned:
        return "This Week"
    return re.sub(r",\s*\d{4}$", "", cleaned)


def sanitize_story(story: dict[str, Any], index: int, feed_key: str) -> dict[str, Any]:
    """Sanitize a single story dict for safe JSON embedding and client-side rendering."""
    story_id = str(story.get("id", f"story-{index + 1}"))
    rank = safe_int(story.get("rank"), index + 1)
    title = str(story.get("title") or "Untitled Story").strip()
    source_type = str(story.get("source_type") or ("rss" if feed_key in ("world", "japan") else "hn")).strip().lower()
    source_type = "rss" if source_type == "rss" else "hn"
    lang = str(story.get("lang") or ("ja" if feed_key == "japan" else "en")).strip().lower()
    lang = "ja" if lang == "ja" else "en"
    if source_type == "rss":
        hn_url = safe_http_url(story.get("hn_url"), "")
    else:
        hn_url = safe_http_url(story.get("hn_url"), "https://news.ycombinator.com")
    article_url = safe_http_url(story.get("url"), hn_url or "#")
    domain = extract_domain(article_url, story.get("domain"))
    source_name = str(story.get("source_name") or "").strip()
    published_at_iso = str(story.get("published_at_iso") or "").strip()
    points = safe_int(story.get("points"), 0)
    comments_count = safe_int(story.get("comments_count"), 0)
    reading_time = max(1, safe_int(story.get("reading_time_min"), 2))
    default_category = {"ai": "AI News", "world": "World", "japan": "国内"}.get(feed_key, "Top Story")
    category = str(story.get("category") or default_category).strip()
    is_hot = bool(story.get("is_hot", False))
    is_advanced = bool(story.get("is_advanced", False))
    is_rising = bool(story.get("is_rising", False))
    tldr = str(story.get("tldr") or "").strip()
    why_it_matters = str(story.get("why_it_matters") or "").strip()

    raw_takeaways = story.get("hn_takeaways") or []
    takeaways = (
        [str(item).strip() for item in raw_takeaways if str(item).strip()]
        if isinstance(raw_takeaways, list)
        else []
    )

    raw_jargon = story.get("jargon_buster") or []
    jargon_items: list[dict[str, str]] = []
    if isinstance(raw_jargon, list):
        for entry in raw_jargon:
            if isinstance(entry, dict):
                term = str(entry.get("term") or "").strip()
                meaning = str(entry.get("meaning") or "").strip()
                if term and meaning:
                    jargon_items.append({"term": term, "meaning": meaning})

    raw_translations = story.get("translations")
    story_translations: dict[str, dict[str, Any]] = {}
    if isinstance(raw_translations, dict):
        for t_lang in ("en", "ja"):
            t_entry = raw_translations.get(t_lang)
            if not isinstance(t_entry, dict):
                continue
            t_obj: dict[str, Any] = {}
            for fld in ("title", "category", "tldr", "why_it_matters"):
                val = str(t_entry.get(fld) or "").strip()
                if val:
                    t_obj[fld] = val
            if isinstance(t_entry.get("hn_takeaways"), list):
                t_tk = [str(item).strip() for item in t_entry["hn_takeaways"] if str(item).strip()]
                if t_tk:
                    t_obj["hn_takeaways"] = t_tk
            if isinstance(t_entry.get("jargon_buster"), list):
                t_jg: list[dict[str, str]] = []
                for j_entry in t_entry["jargon_buster"]:
                    if isinstance(j_entry, dict):
                        jt = str(j_entry.get("term") or "").strip()
                        jm = str(j_entry.get("meaning") or "").strip()
                        if jt and jm:
                            t_jg.append({"term": jt, "meaning": jm})
                if t_jg:
                    t_obj["jargon_buster"] = t_jg
            if t_obj:
                story_translations[t_lang] = t_obj

    return {
        "id": story_id,
        "rank": rank,
        "title": title,
        "url": article_url,
        "hn_url": hn_url,
        "domain": domain,
        "source_type": source_type,
        "source_name": source_name,
        "published_at_iso": published_at_iso,
        "lang": lang,
        "points": points,
        "comments_count": comments_count,
        "reading_time_min": reading_time,
        "category": category,
        "is_hot": is_hot,
        "is_advanced": is_advanced,
        "is_rising": is_rising,
        "tldr": tldr,
        "why_it_matters": why_it_matters,
        "hn_takeaways": takeaways,
        "jargon_buster": jargon_items,
        "translations": story_translations,
    }


def sanitize_feed(
    feed_key: str,
    label: str,
    menu_description: str,
    digest: dict[str, Any] | None,
    fallback_date: str,
    fallback_display_date: str,
    fallback_greeting: str,
    default_subtitle: str,
) -> dict[str, Any]:
    """Normalize and sanitize a daily feed dict."""
    data = digest if isinstance(digest, dict) else {}
    date_slug = str(data.get("date") or fallback_date or "today").strip()
    display_date, _ = format_date_labels(date_slug, data.get("display_date") or fallback_display_date)
    greeting = str(
        data.get("greeting") or fallback_greeting or ("おはようございます" if feed_key == "japan" else "Good Morning")
    ).strip()
    feed_source_type = str(data.get("source_type") or ("rss" if feed_key in ("world", "japan") else "hn")).strip().lower()
    feed_source_type = "rss" if feed_source_type == "rss" else "hn"
    feed_lang = str(data.get("lang") or ("ja" if feed_key == "japan" else "en")).strip().lower()
    feed_lang = "ja" if feed_lang == "ja" else "en"
    subtitle = str(data.get("subtitle") or default_subtitle).strip()
    hot_theme_summary = str(data.get("hot_theme_summary") or "").strip()
    generated_at_iso = str(data.get("generated_at") or "").strip()
    generated_label = format_generated_at(generated_at_iso)
    footer_meta = f"Updated {generated_label} \u00b7 " if generated_label else ""

    raw_feed_trans = data.get("translations")
    feed_translations: dict[str, dict[str, str]] = {}
    if isinstance(raw_feed_trans, dict):
        for t_lang in ("en", "ja"):
            t_entry = raw_feed_trans.get(t_lang)
            if isinstance(t_entry, dict):
                hts = str(t_entry.get("hot_theme_summary") or "").strip()
                if hts:
                    feed_translations[t_lang] = {"hot_theme_summary": hts}

    raw_stories = data.get("stories") or []
    stories = [
        sanitize_story(
            {**s, "source_type": s.get("source_type") or feed_source_type, "lang": s.get("lang") or feed_lang},
            idx,
            feed_key=feed_key,
        )
        for idx, s in enumerate(raw_stories)
        if isinstance(s, dict)
    ] if isinstance(raw_stories, list) else []

    total_stories = len(stories)
    hot_count = sum(1 for s in stories if s["is_hot"])
    advanced_count = sum(1 for s in stories if s["is_advanced"])
    beginner_count = total_stories - advanced_count
    total_read_min = sum(s["reading_time_min"] for s in stories)

    storage_prefix = "hn_ai_briefing_read" if feed_key == "ai" else f"hn_{feed_key}_briefing_read"

    return {
        "key": feed_key,
        "source_type": feed_source_type,
        "lang": feed_lang,
        "label": label,
        "menu_description": menu_description,
        "date": date_slug,
        "display_date": display_date,
        "greeting": greeting,
        "subtitle": subtitle,
        "hot_theme_summary": hot_theme_summary,
        "generated_at": generated_at_iso,
        "translations": feed_translations,
        "footer_meta": footer_meta,
        "storage_key": f"{storage_prefix}_{date_slug}",
        "total_stories": total_stories,
        "hot_count": hot_count,
        "advanced_count": advanced_count,
        "beginner_count": beginner_count,
        "total_read_min": total_read_min,
        "stories": stories,
    }


def sanitize_day_entry(
    date_slug: str,
    ai_digest: dict[str, Any] | None,
    world_digest: dict[str, Any] | None = None,
    japan_digest: dict[str, Any] | None = None,
    is_latest: bool = False,
) -> dict[str, Any]:
    """Build a sanitized single-day archive entry containing AI, World and Japan feeds."""
    primary = next((d for d in (ai_digest, world_digest, japan_digest) if isinstance(d, dict)), {})
    effective_date = str(primary.get("date") or date_slug or "today").strip()
    display_date, short_date = format_date_labels(effective_date, primary.get("display_date"))

    ai_feed = sanitize_feed(
        feed_key="ai",
        label="AI Briefing",
        menu_description="AI news tailored for newcomers",
        digest=ai_digest,
        fallback_date=effective_date,
        fallback_display_date=display_date,
        fallback_greeting="Good Morning",
        default_subtitle="Your Hacker News AI briefing \u2014 tailored for newcomers",
    )
    world_feed = sanitize_feed(
        feed_key="world",
        label="World",
        menu_description="Top international news today",
        digest=world_digest,
        fallback_date=effective_date,
        fallback_display_date=display_date,
        fallback_greeting="Good Morning",
        default_subtitle="Top international news today",
    )
    japan_feed = sanitize_feed(
        feed_key="japan",
        label="Japan",
        menu_description="Top domestic news in Japan",
        digest=japan_digest,
        fallback_date=effective_date,
        fallback_display_date=display_date,
        fallback_greeting="おはようございます",
        default_subtitle="Top domestic news in Japan",
    )

    return {
        "date": effective_date,
        "display_date": display_date,
        "short_date": short_date,
        "is_latest": is_latest,
        "feeds": {
            "ai": ai_feed,
            "world": world_feed,
            "japan": japan_feed,
        },
    }

def sanitize_weekly(weekly: dict[str, Any] | None) -> dict[str, Any] | None:
    """Sanitize a Weekly Conclusion JSON dict into safe render-ready data."""
    if not isinstance(weekly, dict):
        return None

    week_id = str(weekly.get("week_id") or "").strip()
    title = str(weekly.get("title") or "Weekly Conclusion").strip()
    date_range = str(weekly.get("date_range") or "").strip()
    generated_date = str(weekly.get("generated_date") or "").strip()
    display_date = str(weekly.get("display_date") or "").strip()
    raw_days = weekly.get("days_covered") or []
    days_covered = (
        [str(d).strip() for d in raw_days if str(d).strip()]
        if isinstance(raw_days, list)
        else []
    )
    headline = str(weekly.get("headline") or "").strip()
    summary = str(weekly.get("summary") or "").strip()

    raw_w_trans = weekly.get("translations")
    weekly_translations: dict[str, dict[str, str]] = {}
    if isinstance(raw_w_trans, dict):
        ja_w = raw_w_trans.get("ja")
        if isinstance(ja_w, dict):
            ja_obj: dict[str, str] = {}
            for fld in ("headline", "summary"):
                val = str(ja_w.get(fld) or "").strip()
                if val:
                    ja_obj[fld] = val
            if ja_obj:
                weekly_translations["ja"] = ja_obj

    big_picture: list[dict[str, Any]] = []
    for item in weekly.get("big_picture") or []:
        if isinstance(item, dict):
            theme = str(item.get("theme") or "").strip()
            scope = str(item.get("scope") or "AI & Tech").strip()
            explanation = str(item.get("explanation") or "").strip()
            bp_trans: dict[str, dict[str, str]] = {}
            raw_t = item.get("translations")
            if isinstance(raw_t, dict) and isinstance(raw_t.get("ja"), dict):
                ja_t: dict[str, str] = {}
                for fld in ("theme", "explanation"):
                    val = str(raw_t["ja"].get(fld) or "").strip()
                    if val:
                        ja_t[fld] = val
                if ja_t:
                    bp_trans["ja"] = ja_t
            if theme or explanation:
                big_picture.append({"theme": theme, "scope": scope, "explanation": explanation, "translations": bp_trans})

    carry_forward: list[dict[str, Any]] = []
    for item in weekly.get("carry_forward") or []:
        if isinstance(item, dict):
            point = str(item.get("point") or "").strip()
            detail = str(item.get("detail") or "").strip()
            cf_trans: dict[str, dict[str, str]] = {}
            raw_t = item.get("translations")
            if isinstance(raw_t, dict) and isinstance(raw_t.get("ja"), dict):
                ja_t = {}
                for fld in ("point", "detail"):
                    val = str(raw_t["ja"].get(fld) or "").strip()
                    if val:
                        ja_t[fld] = val
                if ja_t:
                    cf_trans["ja"] = ja_t
            if point or detail:
                carry_forward.append({"point": point, "detail": detail, "translations": cf_trans})

    must_reads: list[dict[str, Any]] = []
    for idx, item in enumerate(weekly.get("must_reads") or []):
        if isinstance(item, dict):
            feed_raw = str(item.get("feed") or "ai").strip().lower()
            feed_norm = feed_raw if feed_raw in ("ai", "world", "japan", "overall") else "ai"
            st_raw = str(item.get("source_type") or "").strip().lower()
            source_type = "rss" if (st_raw == "rss" or feed_norm in ("world", "japan")) else "hn"
            mr_lang_raw = str(item.get("lang") or "").strip().lower()
            mr_lang = "ja" if (feed_norm == "japan" or mr_lang_raw == "ja") else "en"
            if source_type == "rss":
                hn_url = safe_http_url(item.get("hn_url"), "")
            else:
                hn_url = safe_http_url(item.get("hn_url"), "https://news.ycombinator.com")
            article_url = safe_http_url(item.get("url"), hn_url or "#")
            domain = extract_domain(article_url, item.get("domain"))
            mr_trans: dict[str, dict[str, str]] = {}
            raw_t = item.get("translations")
            if isinstance(raw_t, dict):
                for t_lang in ("en", "ja"):
                    t_entry = raw_t.get(t_lang)
                    if isinstance(t_entry, dict):
                        t_obj: dict[str, str] = {}
                        for fld in ("title", "why_read"):
                            val = str(t_entry.get(fld) or "").strip()
                            if val:
                                t_obj[fld] = val
                        if t_obj:
                            mr_trans[t_lang] = t_obj
            must_reads.append(
                {
                    "id": str(item.get("id", f"must-read-{idx + 1}")),
                    "date": str(item.get("date") or "").strip(),
                    "feed": feed_norm,
                    "lang": mr_lang,
                    "title": str(item.get("title") or "Untitled Story").strip(),
                    "url": article_url,
                    "hn_url": hn_url,
                    "domain": domain,
                    "source_type": source_type,
                    "source_name": str(item.get("source_name") or "").strip(),
                    "is_hot": bool(item.get("is_hot", False)),
                    "is_advanced": bool(item.get("is_advanced", False)),
                    "is_rising": bool(item.get("is_rising", False)),
                    "why_read": str(item.get("why_read") or "").strip(),
                    "translations": mr_trans,
                }
            )

    vocabulary_recap: list[dict[str, Any]] = []
    for item in weekly.get("vocabulary_recap") or []:
        if isinstance(item, dict):
            term = str(item.get("term") or "").strip()
            meaning = str(item.get("meaning") or "").strip()
            seen_in = str(item.get("seen_in") or "").strip()
            vr_trans: dict[str, dict[str, str]] = {}
            raw_t = item.get("translations")
            if isinstance(raw_t, dict) and isinstance(raw_t.get("ja"), dict):
                ja_t = {}
                for fld in ("term", "meaning", "seen_in"):
                    val = str(raw_t["ja"].get(fld) or "").strip()
                    if val:
                        ja_t[fld] = val
                if ja_t:
                    vr_trans["ja"] = ja_t
            if term and meaning:
                vocabulary_recap.append({"term": term, "meaning": meaning, "seen_in": seen_in, "translations": vr_trans})

    if not (headline or summary or big_picture or carry_forward or must_reads or vocabulary_recap):
        return None

    return {
        "week_id": week_id,
        "title": title,
        "date_range": date_range,
        "short_range": compact_date_range(date_range),
        "generated_date": generated_date,
        "display_date": display_date,
        "days_covered": days_covered,
        "headline": headline,
        "summary": summary,
        "translations": weekly_translations,
        "big_picture": big_picture,
        "carry_forward": carry_forward,
        "must_reads": must_reads,
        "vocabulary_recap": vocabulary_recap,
    }


def safe_json_for_script(payload: Any) -> str:
    """Serialize compact JSON safely for embedding inside a <script> tag."""
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    serialized = serialized.replace("</", "<\\/")
    serialized = re.sub(r"(?i)<script", r"\\u003cscript", serialized)
    return (
        serialized.replace("<!--", "\\u003c!--")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def load_json_dict(path: Path) -> dict[str, Any] | None:
    """Load a JSON object from disk, returning None on missing file or raising on invalid JSON."""
    if not path.exists():
        return None
    parsed = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return parsed


def load_archive_days(archive_dir: Path, max_days: int) -> list[dict[str, Any]]:
    """Load up to max_days most recent YYYY-MM-DD folders from archive_dir, sorted newest-first."""
    if not archive_dir.exists() or not archive_dir.is_dir():
        return []

    dated_dirs: list[tuple[str, Path]] = []
    for child in archive_dir.iterdir():
        if child.is_dir() and DATE_DIR_RE.match(child.name):
            try:
                datetime.strptime(child.name, "%Y-%m-%d")
            except ValueError:
                continue
            dated_dirs.append((child.name, child))

    dated_dirs.sort(key=lambda item: item[0], reverse=True)

    days: list[dict[str, Any]] = []
    limit = max(1, max_days)
    for date_slug, folder in dated_dirs:
        if len(days) >= limit:
            break
        ai_path = folder / "ai.json"
        world_path = folder / "world.json"
        japan_path = folder / "japan.json"
        legacy_overall = folder / "overall.json"
        if not (ai_path.exists() or world_path.exists() or japan_path.exists() or legacy_overall.exists()):
            continue
        ai_data = load_json_dict(ai_path)
        world_data = load_json_dict(world_path)
        japan_data = load_json_dict(japan_path)
        days.append(
            sanitize_day_entry(
                date_slug=date_slug,
                ai_digest=ai_data,
                world_digest=world_data,
                japan_digest=japan_data,
                is_latest=(len(days) == 0),
            )
        )
    return days


def load_latest_weekly(weekly_dir: Path) -> dict[str, Any] | None:
    """Load the latest valid Weekly Conclusion JSON file from weekly_dir."""
    if not weekly_dir.exists() or not weekly_dir.is_dir():
        return None

    candidates: list[tuple[str, str, str, dict[str, Any]]] = []
    for path in sorted(weekly_dir.glob("*.json")):
        data = load_json_dict(path)
        if data is None:
            continue
        sanitized = sanitize_weekly(data)
        if sanitized is None:
            continue
        candidates.append(
            (
                sanitized.get("generated_date") or "",
                sanitized.get("week_id") or "",
                path.stem,
                sanitized,
            )
        )

    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def sanitize_read_state(raw: Any) -> dict[str, list[str]]:
    """Sanitize a read-state dict into {storage_key: [unique_story_ids...]}."""
    if not isinstance(raw, dict):
        return {}
    source = raw.get("by_storage_key") if isinstance(raw.get("by_storage_key"), dict) else raw
    sanitized: dict[str, list[str]] = {}
    for key, values in source.items():
        if not isinstance(key, str):
            continue
        clean_key = key.strip()
        if not clean_key or clean_key == "updated_at":
            continue
        if not isinstance(values, (list, tuple, set)):
            continue
        seen: set[str] = set()
        clean_ids: list[str] = []
        for item in values:
            if item is None:
                continue
            sid = str(item).strip()
            if sid and sid not in seen:
                seen.add(sid)
                clean_ids.append(sid)
        if clean_ids:
            sanitized[clean_key] = clean_ids
    return sanitized


def load_read_state(path: Path | None) -> dict[str, list[str]]:
    """Load persisted read-state JSON from disk, returning {} if absent."""
    if path is None or not path.exists():
        return {}
    parsed = load_json_dict(path)
    return sanitize_read_state(parsed)


def merge_read_state_file(read_state_path: Path, incoming_spec: str) -> dict[str, list[str]]:
    """Merge incoming read-progress JSON (raw string or file path) into read_state_path."""
    existing = load_read_state(read_state_path)
    trimmed = incoming_spec.strip()
    if trimmed.startswith("{"):
        incoming_raw = json.loads(trimmed)
    else:
        incoming_path = Path(trimmed)
        if not incoming_path.exists():
            raise ValueError(f"Merge read-state file not found: {incoming_path}")
        incoming_raw = load_json_dict(incoming_path)
    if not isinstance(incoming_raw, dict):
        raise ValueError("Incoming read-state payload must be a JSON object")

    incoming = sanitize_read_state(incoming_raw)
    merged: dict[str, list[str]] = {k: list(v) for k, v in existing.items()}
    for storage_key, ids in incoming.items():
        current = merged.get(storage_key, [])
        seen = set(current)
        for sid in ids:
            if sid not in seen:
                seen.add(sid)
                current.append(sid)
        if current:
            merged[storage_key] = current

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "by_storage_key": merged,
    }
    read_state_path.parent.mkdir(parents=True, exist_ok=True)
    read_state_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return merged


def build_payload(
    days: list[dict[str, Any]],
    weekly: dict[str, Any] | None = None,
    persisted_read: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Assemble the complete sanitized payload embedded in #briefing-data."""
    default_date = days[0]["date"] if days else "today"
    return {
        "defaultDate": default_date,
        "defaultFeed": "ai",
        "days": days,
        "weekly": weekly,
        "persisted_read": persisted_read or {},
    }


I18N_DICT: dict[str, dict[str, str]] = {
    "en": {
        "langToggleLabel": "\u65e5\u672c\u8a9e",
        "langToggleAria": "Switch display language to Japanese",
        "feedAi": "AI Briefing",
        "feedAiDesc": "AI news tailored for newcomers",
        "feedWorld": "World",
        "feedWorldDesc": "Top international news today",
        "feedJapan": "Japan",
        "feedJapanDesc": "Top domestic news in Japan",
        "feedWeekly": "Weekly Conclusion",
        "feedWeeklyDesc": "What to carry forward from this week",
        "feedOverall": "Overall",
        "greetingDaily": "Good Morning.",
        "greetingWeekly": "{week_id}.",
        "subtitleAi": "Your Hacker News AI briefing \u2014 tailored for newcomers",
        "subtitleWorld": "Top international news today",
        "subtitleJapan": "Top domestic news in Japan",
        "subtitleWeekly": "What to carry forward from this week across AI, World & Japan",
        "progressRead": "{r} of {t} read",
        "summaryStoryOne": "{n} story",
        "summaryStoryMany": "{n} stories",
        "readTimeMin": "~{m} min read",
        "summaryHot": "{n} Hot",
        "summaryAdvanced": "{n} Advanced",
        "hideRead": "Hide read",
        "expandDetails": "Expand details",
        "collapseDetails": "Collapse details",
        "filterAll": "All",
        "filterHot": "Hot Topic",
        "filterBeginner": "Beginner",
        "filterAdvanced": "Advanced",
        "pulseToday": "Today\u2019s Pulse",
        "pulseDaily": "Daily Pulse \u00b7 {date}",
        "weeklyBannerReady": "Weekly Conclusion ready ({range})",
        "todaySuffix": " (Today)",
        "dateReadBadge": "{r}/{t} read",
        "noStoriesBadge": "No stories",
        "badgeHot": "Hot Topic",
        "badgeRising": "Rising",
        "badgeAdvanced": "Advanced",
        "badgeBeginner": "Beginner-Friendly",
        "metaPoints": "{n} pts",
        "metaComments": "{n} comments",
        "fallbackNativeEn": "Original (EN)",
        "fallbackNativeJa": "\u539f\u6587 (JA)",
        "whyItMatters": "Why it matters",
        "hnCommunityTakeaways": "HN Community Takeaways",
        "keyContext": "Key Context",
        "jargonHeadingAi": "New to AI? Jargon Buster",
        "jargonHeadingPlain": "Plain-English Jargon Buster",
        "keyTerms": "Key Terms",
        "glossary": "Glossary",
        "drawerHnTakeaways": "HN Takeaways ({n})",
        "drawerKeyContext": "Key Context ({n})",
        "drawerJargonBuster": "Jargon Buster ({n})",
        "drawerKeyTerms": "Key Terms ({n})",
        "readArticle": "Read Article",
        "readOnHn": "Read on HN",
        "hnDiscussion": "HN Discussion",
        "markRead": "Mark Read",
        "markedRead": "Read",
        "weeklyBigPicture": "The Week\u2019s Big Picture",
        "weeklyCarryForward": "What to Carry Forward",
        "weeklyMustReads": "Top Must-Reads of the Week",
        "weeklyVocabRecap": "Weekly AI Vocabulary Recap",
        "weeklyWhyRead": "Why read it",
        "backToDaily": "Back to Daily Briefing",
        "scopeAi": "AI",
        "scopeWorld": "World",
        "scopeJapan": "Japan",
        "scopeAiTech": "AI & Tech",
        "scopeOverall": "Overall",
        "daysCoveredOne": "{n} day covered",
        "daysCoveredMany": "{n} days covered",
        "updatedMeta": "Updated {ts} \u00b7 ",
        "footerSourceAi": "Curated from Hacker News",
        "footerSourceWorld": "Curated from BBC World & The Guardian",
        "footerSourceJapan": "Curated from NHK News",
        "footerSourceWeekly": "Curated from Hacker News, BBC, The Guardian & NHK",
        "resetReadProgress": "Reset read progress",
        "showAllStories": "Show All Stories",
        "emptyCaughtUpTitle": "You\u2019re all caught up here",
        "emptyCaughtUpDesc": "No stories match the current filter.",
        "emptyNoArchiveTitle": "No stories loaded for this date",
        "emptyNoArchiveDesc": "Archive not available for this feed on this date.",
        "storageSavedLocal": "Saved locally \u00b7 Copy Read Sync",
        "storageSessionOnly": "Session-only storage \u00b7 Click Copy Read Progress to save permanently",
        "copyReadProgress": "Copy Read Progress",
        "copyCopied": "Copied! Paste to Antigravity to save",
        "copyUnavailable": "Copy unavailable",
        "themeLight": "Light",
        "themeDark": "Dark",
        "gistSync": "Sync",
        "gistSynced": "Synced",
        "gistSyncing": "Syncing\u2026",
        "gistSyncError": "Sync Error",
        "gistStorageSynced": "Synced via private GitHub Gist",
        "gistStorageSyncing": "Syncing via private GitHub Gist\u2026",
        "gistStoragePaused": "Saved locally \u00b7 Gist sync paused",
        "gistNever": "never",
        "gistSyncedNow": "Synced just now.",
        "gistPasteToken": "Paste a GitHub token first.",
        "gistDisconnected": "Disconnected. Read marks stay on this device only.",
        "gistErrAuth": "GitHub rejected the token ({status}). Check it is valid, not expired, and has Account permissions \u2192 Gists: Read and write.",
        "gistErrHttp": "GitHub returned an error ({status}). Your local marks are kept; try again later.",
        "gistErrOffline": "Offline or GitHub unreachable. Your local marks are kept and will sync when you reconnect.",
        "gistModalTitle": "Cloud Sync",
        "gistClose": "Close",
        "gistModalDesc": "Your read marks sync automatically across PC & phone via a private GitHub Gist (hn-ai-briefing-read-state.json). Your token is stored only in this device's browser (localStorage) and never uploaded to the repo.",
        "gistTokenHelpPre": "Create a fine-grained token at",
        "gistTokenHelpMid": "and set",
        "gistTokenHelpPerm": "Account permissions \u2192 Gists: Read and write",
        "gistTokenHelpPost": "(no repository permissions needed).",
        "gistTokenLabel": "GitHub token",
        "gistTokenPlaceholder": "github_pat_... or ghp_...",
        "gistConnectBtn": "Connect & Sync",
        "gistConnectedLabel": "Connected \u00b7 private Gist",
        "gistLastSyncedLabel": "Last synced:",
        "gistSyncNow": "Sync Now",
        "gistDisconnect": "Disconnect",
    },
    "ja": {
        "langToggleLabel": "EN",
        "langToggleAria": "表示言語を英語に切り替え",
        "feedAi": "AIブリーフィング",
        "feedAiDesc": "AI初心者向けの注目ニュース",
        "feedWorld": "世界",
        "feedWorldDesc": "今日の海外主要ニュース",
        "feedJapan": "国内",
        "feedJapanDesc": "今日の日本の主要ニュース",
        "feedWeekly": "週間まとめ",
        "feedWeeklyDesc": "今週の振り返りと重要ポイント",
        "feedOverall": "総合",
        "greetingDaily": "おはようございます。",
        "greetingWeekly": "{week_id}",
        "subtitleAi": "初心者向けに厳選したHacker NewsのAIニュース",
        "subtitleWorld": "今日の海外主要ニュース",
        "subtitleJapan": "今日の日本の主要ニュース",
        "subtitleWeekly": "今週のAI・世界・国内ニュースから押さえるべきポイント",
        "progressRead": "{r}/{t} 既読",
        "summaryStoryOne": "{n}件",
        "summaryStoryMany": "{n}件",
        "readTimeMin": "約{m}分",
        "summaryHot": "注目 {n}",
        "summaryAdvanced": "発展 {n}",
        "hideRead": "既読を隠す",
        "expandDetails": "詳細を開く",
        "collapseDetails": "詳細を閉じる",
        "filterAll": "すべて",
        "filterHot": "注目",
        "filterBeginner": "基礎",
        "filterAdvanced": "発展",
        "pulseToday": "今日のハイライト",
        "pulseDaily": "ハイライト \u00b7 {date}",
        "weeklyBannerReady": "週間まとめを公開中（{range}）",
        "todaySuffix": "（今日）",
        "dateReadBadge": "{r}/{t} 既読",
        "noStoriesBadge": "記事なし",
        "badgeHot": "注目",
        "badgeRising": "急上昇",
        "badgeAdvanced": "発展",
        "badgeBeginner": "入門向け",
        "metaPoints": "{n} pt",
        "metaComments": "{n} 件",
        "fallbackNativeEn": "Original (EN)",
        "fallbackNativeJa": "原文 (JA)",
        "whyItMatters": "なぜ重要か",
        "hnCommunityTakeaways": "HNの主な意見",
        "keyContext": "重要ポイント",
        "jargonHeadingAi": "用語解説",
        "jargonHeadingPlain": "用語解説",
        "keyTerms": "キーワード解説",
        "glossary": "用語",
        "drawerHnTakeaways": "HNの意見 ({n})",
        "drawerKeyContext": "重要ポイント ({n})",
        "drawerJargonBuster": "用語解説 ({n})",
        "drawerKeyTerms": "キーワード解説 ({n})",
        "readArticle": "記事を読む",
        "readOnHn": "HNで読む",
        "hnDiscussion": "HNの議論",
        "markRead": "既読にする",
        "markedRead": "既読",
        "weeklyBigPicture": "今週の全体像",
        "weeklyCarryForward": "来週へ活かすポイント",
        "weeklyMustReads": "今週の必読記事",
        "weeklyVocabRecap": "今週のAI用語まとめ",
        "weeklyWhyRead": "読むべき理由",
        "backToDaily": "デイリーに戻る",
        "scopeAi": "AI",
        "scopeWorld": "世界",
        "scopeJapan": "国内",
        "scopeAiTech": "AI・テック",
        "scopeOverall": "総合",
        "daysCoveredOne": "{n}日分を集計",
        "daysCoveredMany": "{n}日分を集計",
        "updatedMeta": "更新: {ts} \u00b7 ",
        "footerSourceAi": "Hacker Newsより厳選",
        "footerSourceWorld": "BBC World・The Guardianより厳選",
        "footerSourceJapan": "NHKニュースより厳選",
        "footerSourceWeekly": "Hacker News・BBC・The Guardian・NHKより厳選",
        "resetReadProgress": "既読をリセット",
        "showAllStories": "すべて表示",
        "emptyCaughtUpTitle": "すべて確認済みです",
        "emptyCaughtUpDesc": "現在のフィルターに一致する記事はありません。",
        "emptyNoArchiveTitle": "この日の記事はありません",
        "emptyNoArchiveDesc": "この日のアーカイブはまだありません。",
        "storageSavedLocal": "ローカル保存済み \u00b7 既読同期コピー",
        "storageSessionOnly": "一時保存のみ \u00b7 「既読をコピー」で保存してください",
        "copyReadProgress": "既読をコピー",
        "copyCopied": "コピーしました",
        "copyUnavailable": "コピーできません",
        "themeLight": "ライト",
        "themeDark": "ダーク",
        "gistSync": "同期",
        "gistSynced": "同期済み",
        "gistSyncing": "同期中\u2026",
        "gistSyncError": "同期エラー",
        "gistStorageSynced": "非公開GitHub Gistで同期済み",
        "gistStorageSyncing": "非公開GitHub Gistと同期中\u2026",
        "gistStoragePaused": "ローカル保存済み \u00b7 Gist同期一時停止",
        "gistNever": "未同期",
        "gistSyncedNow": "たった今同期しました。",
        "gistPasteToken": "先にGitHubトークンを入力してください。",
        "gistDisconnected": "連携を解除しました。既読状態はこの端末のみに保存されます。",
        "gistErrAuth": "GitHubがトークンを拒否しました（{status}）。有効期限と権限（Account permissions \u2192 Gists: Read and write）を確認してください。",
        "gistErrHttp": "GitHubエラー（{status}）。ローカルの既読は保持されています。後ほど再試行してください。",
        "gistErrOffline": "オフラインまたはGitHubに接続できません。ローカルの既読は再接続時に同期されます。",
        "gistModalTitle": "クラウド同期",
        "gistClose": "閉じる",
        "gistModalDesc": "非公開GitHub Gist（hn-ai-briefing-read-state.json）でPCとスマホの既読状態を自動同期します。トークンはこの端末のブラウザ（localStorage）のみに保存されます。",
        "gistTokenHelpPre": "Fine-grainedトークンを",
        "gistTokenHelpMid": "で作成し、",
        "gistTokenHelpPerm": "Account permissions \u2192 Gists: Read and write",
        "gistTokenHelpPost": "を設定してください（リポジトリ権限は不要）。",
        "gistTokenLabel": "GitHubトークン",
        "gistTokenPlaceholder": "github_pat_... または ghp_...",
        "gistConnectBtn": "連携して同期",
        "gistConnectedLabel": "連携済み \u00b7 非公開Gist",
        "gistLastSyncedLabel": "最終同期:",
        "gistSyncNow": "今すぐ同期",
        "gistDisconnect": "連携解除",
    },
}


def build_html(
    digest: dict[str, Any] | None = None,
    world_digest: dict[str, Any] | None = None,
    japan_digest: dict[str, Any] | None = None,
    *,
    days: list[dict[str, Any]] | None = None,
    weekly: dict[str, Any] | None = None,
    persisted_read: dict[str, list[str]] | None = None,
    standalone: bool = False,
) -> str:
    """Build the complete standalone iOS Briefing HTML page.

    Accepts either pre-loaded `days` (multi-day archive) or single-day `digest`/`world_digest`/`japan_digest`
    for 100% backward compatibility.
    """
    if days is None:
        fallback_date = str((digest or world_digest or japan_digest or {}).get("date") or "today")
        days = [
            sanitize_day_entry(
                date_slug=fallback_date,
                ai_digest=digest,
                world_digest=world_digest,
                japan_digest=japan_digest,
                is_latest=True,
            )
        ]

    sanitized_weekly = sanitize_weekly(weekly) if weekly is not None else None
    sanitized_persisted_read = sanitize_read_state(persisted_read) if persisted_read else {}
    payload = build_payload(days=days, weekly=sanitized_weekly, persisted_read=sanitized_persisted_read)
    payload_json = safe_json_for_script(payload)

    initial_day = days[0]
    initial_ai = initial_day["feeds"]["ai"]
    initial_world = initial_day["feeds"]["world"]
    initial_japan = initial_day["feeds"]["japan"]
    initial_display_upper = initial_ai["display_date"].upper()
    initial_story_word = "story" if initial_ai["total_stories"] == 1 else "stories"
    pulse_hidden_cls = "" if initial_ai["hot_theme_summary"] else "hidden"

    has_weekly = sanitized_weekly is not None
    weekly_short_range = sanitized_weekly["short_range"] if sanitized_weekly else ""
    weekly_banner_hidden_cls = "" if has_weekly else "hidden"

    weekly_menu_option_html = ""
    if has_weekly:
        weekly_menu_option_html = f"""
            <button type="button"
                    role="menuitemradio"
                    aria-checked="false"
                    data-feed-option="weekly"
                    class="feed-option w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
              <span class="feed-option-icon inline-flex items-center justify-center w-8 h-8 rounded-xl border shrink-0 transition-colors" aria-hidden="true">
                {SVG_WEEKLY}
              </span>
              <span class="flex-1 min-w-0">
                <span class="flex items-center flex-wrap gap-2">
                  <span data-i18n="feedWeekly" class="text-sm font-semibold text-[var(--foreground)] whitespace-normal break-normal leading-snug">Weekly Conclusion</span>
                  <span id="menu-range-weekly" class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold tabular-nums text-[var(--muted-foreground)] shrink-0">{esc(weekly_short_range)}</span>
                </span>
                <span data-i18n="feedWeeklyDesc" class="block text-xs text-[var(--muted-foreground)] whitespace-normal leading-snug mt-0.5">What to carry forward from this week</span>
              </span>
              <span class="feed-option-check text-[var(--primary)] shrink-0 transition-opacity" aria-hidden="true">
                {SVG_MENU_CHECK}
              </span>
            </button>"""

    icons_js_json = safe_json_for_script(
        {
            "flame": SVG_FLAME,
            "rising": SVG_RISING,
            "graduation": SVG_GRADUATION,
            "sparkle": SVG_SPARKLE,
            "globe": SVG_GLOBE,
            "arrowUp": SVG_ARROW_UP,
            "chat": SVG_CHAT,
            "clock": SVG_CLOCK,
            "chevron": SVG_CHEVRON,
            "external": SVG_EXTERNAL,
            "check": SVG_CHECK,
            "menuCheck": SVG_MENU_CHECK,
            "users": SVG_USERS,
            "book": SVG_BOOK,
            "calendar": SVG_CALENDAR,
            "layers": SVG_LAYERS,
            "lightbulb": SVG_LIGHTBULB,
            "bookmark": SVG_BOOKMARK,
            "arrowLeft": SVG_ARROW_LEFT,
            "weekly": SVG_WEEKLY,
        }
    )
    i18n_js_json = safe_json_for_script(I18N_DICT)

    tailwind_src = STANDALONE_TAILWIND_SRC if standalone else ALLOWLISTED_TAILWIND_SRC
    viewport_meta = (
        '<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />'
        if standalone
        else '<meta name="viewport" content="width=device-width, initial-scale=1.0" />'
    )
    standalone_head_tags = ""
    standalone_theme_css = ""
    standalone_body_pad = ""
    standalone_theme_btn = ""
    standalone_theme_js = ""
    standalone_gist_modal = ""
    gist_hook_toggle = ""
    gist_hook_clear = ""

    if standalone:
        gist_hook_toggle = (
            'if (typeof queueGistDelta === "function") '
            '{ queueGistDelta(feedObj.storage_key, readSet.has(storyId) ? "add" : "remove", storyId); }'
        )
        gist_hook_clear = (
            'if (typeof queueGistDelta === "function") '
            '{ queueGistDelta(feedObj.storage_key, "clear", null); }'
        )
        standalone_head_tags = """
  <link rel="manifest" href="manifest.webmanifest" />
  <link rel="icon" type="image/svg+xml" href="icon.svg" />
  <link rel="apple-touch-icon" href="icon.svg" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="default" />
  <meta name="apple-mobile-web-app-title" content="AI Briefing" />
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="#F2F2F7" />
  <meta name="theme-color" media="(prefers-color-scheme: dark)" content="#000000" />"""

        standalone_theme_css = """
    /* Native iOS Light & Dark semantic tokens for standalone web & PWA */
    :root {
      --background: #F2F2F7;
      --content: #F9F9FB;
      --card: #FFFFFF;
      --card-border: rgba(60, 60, 67, 0.12);
      --border: rgba(60, 60, 67, 0.18);
      --foreground: #1C1C1E;
      --muted-foreground: #6C6C70;
      --primary: #007AFF;
      --primary-foreground: #FFFFFF;
      --secondary: #E5E5EA;
      --secondary-foreground: #1C1C1E;
      --link: #007AFF;
      --error: #FF3B30;
      --warning: #FF9500;
      --success: #34C759;
      color-scheme: light;
    }

    @media (prefers-color-scheme: dark) {
      :root:not([data-theme="light"]) {
        --background: #000000;
        --content: #1C1C1E;
        --card: #141416;
        --card-border: rgba(255, 255, 255, 0.10);
        --border: rgba(255, 255, 255, 0.16);
        --foreground: #F2F2F7;
        --muted-foreground: #98989F;
        --primary: #0A84FF;
        --primary-foreground: #FFFFFF;
        --secondary: #2C2C2E;
        --secondary-foreground: #F2F2F7;
        --link: #0A84FF;
        --error: #FF453A;
        --warning: #FF9F0A;
        --success: #30D158;
        color-scheme: dark;
      }
    }

    html[data-theme="dark"] {
      --background: #000000;
      --content: #1C1C1E;
      --card: #141416;
      --card-border: rgba(255, 255, 255, 0.10);
      --border: rgba(255, 255, 255, 0.16);
      --foreground: #F2F2F7;
      --muted-foreground: #98989F;
      --primary: #0A84FF;
      --primary-foreground: #FFFFFF;
      --secondary: #2C2C2E;
      --secondary-foreground: #F2F2F7;
      --link: #0A84FF;
      --error: #FF453A;
      --warning: #FF9F0A;
      --success: #30D158;
      color-scheme: dark;
    }

    body {
      font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", "Segoe UI", system-ui, sans-serif;
      padding-top: env(safe-area-inset-top);
      padding-bottom: env(safe-area-inset-bottom);
      padding-left: env(safe-area-inset-left);
      padding-right: env(safe-area-inset-right);
    }

    /* Cloud Sync (private GitHub Gist) modal */
    .gist-backdrop {
      background-color: color-mix(in srgb, var(--foreground) 38%, transparent);
      -webkit-backdrop-filter: blur(6px);
      backdrop-filter: blur(6px);
    }
    .gist-card {
      background-color: var(--card);
      border: 1px solid var(--card-border);
      color: var(--foreground);
      box-shadow: 0 -8px 40px color-mix(in srgb, var(--foreground) 22%, transparent);
      max-height: calc(100vh - 2rem);
      overflow-y: auto;
    }
    .gist-input {
      background-color: var(--content);
      border: 1px solid var(--border);
      color: var(--foreground);
    }
    .gist-input:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px color-mix(in srgb, var(--primary) 25%, transparent);
    }
    .gist-primary-btn {
      background-color: var(--primary);
      color: var(--primary-foreground);
    }
    .gist-primary-btn:disabled { opacity: 0.55; cursor: default; }
    .gist-secondary-btn {
      background-color: var(--content);
      border: 1px solid var(--border);
      color: var(--foreground);
    }
    .gist-danger-btn {
      background-color: color-mix(in srgb, var(--error) 12%, transparent);
      border: 1px solid color-mix(in srgb, var(--error) 35%, transparent);
      color: var(--error);
    }
    .gist-feedback-ok { color: var(--success); }
    .gist-feedback-error { color: var(--error); }
    .gist-feedback-warn { color: var(--warning); }
    .gist-feedback-info { color: var(--muted-foreground); }
"""

        standalone_theme_btn = """
          <button id="theme-toggle-btn"
                  type="button"
                  aria-label="Toggle Light or Dark theme"
                  class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-[var(--primary)] transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
            <span id="theme-toggle-label">Theme</span>
          </button>
          <button id="gist-sync-btn"
                  type="button"
                  aria-haspopup="dialog"
                  aria-controls="gist-sync-modal"
                  aria-label="Cloud Sync via private GitHub Gist"
                  class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-[var(--primary)] transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.5 19H7a5 5 0 1 1 .9-9.92A6 6 0 0 1 19.4 11 4 4 0 0 1 17.5 19z"/></svg>
            <span id="gist-sync-dot" class="hidden w-2 h-2 rounded-full bg-[var(--success)] shrink-0" aria-hidden="true"></span>
            <span id="gist-sync-label">Sync</span>
          </button>"""

        standalone_gist_modal = """
  <!-- Cloud Sync modal (standalone only) -->
  <div id="gist-sync-modal"
       role="dialog"
       aria-modal="true"
       aria-labelledby="gist-sync-modal-title"
       class="hidden fixed inset-0 z-50 flex items-end sm:items-center justify-center p-4">
    <div id="gist-sync-backdrop" class="gist-backdrop absolute inset-0"></div>
    <div class="gist-card relative w-full max-w-md rounded-3xl p-5 space-y-4">
      <div class="flex items-center justify-between gap-3">
        <h2 id="gist-sync-modal-title" data-i18n="gistModalTitle" class="text-lg font-bold tracking-tight">Cloud Sync</h2>
        <button id="gist-sync-close-btn" type="button" data-i18n="gistClose" class="gist-secondary-btn px-3 py-1.5 rounded-full text-xs font-semibold cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">Close</button>
      </div>
      <p data-i18n="gistModalDesc" class="text-sm leading-snug text-[var(--muted-foreground)]">Your read marks sync automatically across PC &amp; phone via a private GitHub Gist (hn-ai-briefing-read-state.json). Your token is stored only in this device's browser (localStorage) and never uploaded to the repo.</p>
      <p class="text-xs leading-snug text-[var(--muted-foreground)]"><span data-i18n="gistTokenHelpPre">Create a fine-grained token at</span> <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener noreferrer" class="text-[var(--link)] hover:underline font-semibold">github.com/settings/personal-access-tokens/new</a> <span data-i18n="gistTokenHelpMid">and set</span> <strong data-i18n="gistTokenHelpPerm">Account permissions &rarr; Gists: Read and write</strong> <span data-i18n="gistTokenHelpPost">(no repository permissions needed).</span></p>
      <div id="gist-connect-panel" class="space-y-2">
        <label for="gist-token-input" data-i18n="gistTokenLabel" class="text-xs font-semibold text-[var(--muted-foreground)]">GitHub token</label>
        <input id="gist-token-input" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" data-i18n-placeholder="gistTokenPlaceholder" placeholder="github_pat_... or ghp_..." class="gist-input w-full rounded-xl px-3 py-2.5 text-sm" />
        <button id="gist-connect-btn" type="button" data-i18n="gistConnectBtn" class="gist-primary-btn w-full rounded-xl px-4 py-2.5 text-sm font-semibold cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">Connect &amp; Sync</button>
      </div>
      <div id="gist-connected-panel" class="hidden space-y-3">
        <div class="flex items-center gap-2 text-sm font-semibold">
          <span class="w-2 h-2 rounded-full bg-[var(--success)] shrink-0" aria-hidden="true"></span>
          <span data-i18n="gistConnectedLabel">Connected &middot; private Gist</span>
        </div>
        <p class="text-xs text-[var(--muted-foreground)]"><span data-i18n="gistLastSyncedLabel">Last synced:</span> <span id="gist-last-synced">never</span></p>
        <div class="flex flex-wrap gap-2">
          <button id="gist-sync-now-btn" type="button" data-i18n="gistSyncNow" class="gist-primary-btn flex-1 rounded-xl px-4 py-2.5 text-sm font-semibold cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">Sync Now</button>
          <button id="gist-disconnect-btn" type="button" data-i18n="gistDisconnect" class="gist-danger-btn flex-1 rounded-xl px-4 py-2.5 text-sm font-semibold cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">Disconnect</button>
        </div>
      </div>
      <p id="gist-sync-feedback" role="status" aria-live="polite" class="gist-feedback-info text-xs leading-snug"></p>
    </div>
  </div>
"""

        standalone_theme_js = """
      // Standalone Light/Dark theme persistence (hn_briefing_theme)
      (function initStandaloneTheme() {
        var THEME_KEY = "hn_briefing_theme";
        var rootEl = document.documentElement;
        var themeBtn = document.getElementById("theme-toggle-btn");
        var themeLabel = document.getElementById("theme-toggle-label");

        function getSystemTheme() {
          try {
            return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
          } catch (_) {
            return "light";
          }
        }

        function currentEffectiveTheme() {
          var explicit = rootEl.getAttribute("data-theme");
          return explicit === "dark" || explicit === "light" ? explicit : getSystemTheme();
        }

        function applyTheme(themeVal, persist) {
          if (themeVal === "dark" || themeVal === "light") {
            rootEl.setAttribute("data-theme", themeVal);
            if (persist) {
              try {
                window.localStorage.setItem(THEME_KEY, themeVal);
              } catch (_) {}
            }
          }
          if (themeLabel) {
            var active = currentEffectiveTheme();
            themeLabel.textContent = active === "dark" ? t("themeDark") : t("themeLight");
          }
        }

        refreshThemeUI = function () {
          applyTheme(null, false);
        };

        try {
          var saved = window.localStorage.getItem(THEME_KEY);
          if (saved === "dark" || saved === "light") {
            applyTheme(saved, false);
          } else {
            applyTheme(null, false);
          }
        } catch (_) {
          applyTheme(null, false);
        }

        if (themeBtn) {
          themeBtn.addEventListener("click", function () {
            var next = currentEffectiveTheme() === "dark" ? "light" : "dark";
            applyTheme(next, true);
          });
        }
      })();
"""
        standalone_theme_js += STANDALONE_GIST_JS

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  {viewport_meta}
  <title>{esc(initial_ai["label"])} &middot; {esc(initial_display_upper)}</title>{standalone_head_tags}
  <script src="{tailwind_src}"></script>
  <style>{standalone_theme_css}
    /* Semantic variable tints (adapts to Light & Dark themes automatically) */
    .pulse-card {{
      background: color-mix(in srgb, var(--primary) 7%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 24%, var(--border));
    }}

    .weekly-banner {{
      background: color-mix(in srgb, var(--primary) 9%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 28%, var(--border));
    }}

    .weekly-banner-btn:hover {{
      background: color-mix(in srgb, var(--primary) 13%, transparent);
    }}

    .story-card {{
      box-shadow: 0 1px 2px color-mix(in srgb, var(--foreground) 5%, transparent);
    }}

    .story-card-hot {{
      border-color: color-mix(in srgb, var(--error) 34%, var(--border));
    }}

    .story-card[data-read="true"] {{
      opacity: 0.72;
    }}

    .story-card[data-read="true"] .mark-read-btn {{
      background: color-mix(in srgb, var(--success) 15%, var(--card));
      border-color: color-mix(in srgb, var(--success) 40%, var(--border));
      color: var(--success);
    }}

    .badge-hot {{
      background: color-mix(in srgb, var(--error) 14%, transparent);
      color: var(--error);
      border: 1px solid color-mix(in srgb, var(--error) 34%, transparent);
    }}

    .badge-rising {{
      background: color-mix(in srgb, var(--warning) 15%, transparent);
      color: var(--warning);
      border: 1px solid color-mix(in srgb, var(--warning) 36%, transparent);
    }}

    .badge-advanced {{
      background: color-mix(in srgb, var(--primary) 14%, transparent);
      color: var(--primary);
      border: 1px solid color-mix(in srgb, var(--primary) 34%, transparent);
    }}

    .badge-advanced-subtle {{
      background: color-mix(in srgb, var(--primary) 12%, transparent);
      color: var(--primary);
    }}

    .badge-beginner {{
      background: color-mix(in srgb, var(--success) 13%, transparent);
      color: var(--success);
      border: 1px solid color-mix(in srgb, var(--success) 32%, transparent);
    }}

    .badge-scope-ai {{
      background: color-mix(in srgb, var(--primary) 13%, transparent);
      color: var(--primary);
      border: 1px solid color-mix(in srgb, var(--primary) 30%, transparent);
    }}

    .badge-scope-aitech {{
      background: color-mix(in srgb, var(--primary) 9%, color-mix(in srgb, var(--warning) 8%, transparent));
      color: color-mix(in srgb, var(--primary) 60%, var(--warning));
      border: 1px solid color-mix(in srgb, var(--primary) 24%, var(--warning));
    }}

    .badge-scope-world {{
      background: color-mix(in srgb, var(--link) 13%, transparent);
      color: var(--link);
      border: 1px solid color-mix(in srgb, var(--link) 30%, transparent);
    }}

    .badge-scope-japan {{
      background: color-mix(in srgb, var(--error) 11%, transparent);
      color: color-mix(in srgb, var(--error) 70%, var(--warning));
      border: 1px solid color-mix(in srgb, var(--error) 28%, transparent);
    }}

    .badge-scope-overall {{
      background: color-mix(in srgb, var(--success) 12%, transparent);
      color: var(--success);
      border: 1px solid color-mix(in srgb, var(--success) 28%, transparent);
    }}

    .badge-scope-both {{
      background: color-mix(in srgb, var(--warning) 14%, transparent);
      color: var(--warning);
      border: 1px solid color-mix(in srgb, var(--warning) 32%, transparent);
    }}

    .badge-read-done {{
      background: color-mix(in srgb, var(--success) 14%, var(--content));
      border-color: color-mix(in srgb, var(--success) 36%, var(--card-border));
      color: var(--success);
    }}

    .jargon-box-advanced {{
      background: color-mix(in srgb, var(--primary) 6%, var(--content));
      border-color: color-mix(in srgb, var(--primary) 24%, var(--card-border));
    }}

    .segment-btn[aria-pressed="true"] {{
      background: var(--card);
      color: var(--foreground);
      border-color: var(--border);
      box-shadow: 0 1px 3px color-mix(in srgb, var(--foreground) 10%, transparent);
    }}

    .segment-btn[aria-pressed="false"] {{
      background: transparent;
      color: var(--muted-foreground);
      border-color: transparent;
    }}

    .segment-btn[aria-pressed="false"]:hover {{
      color: var(--foreground);
    }}

    .toggle-pill[aria-pressed="true"] {{
      background: color-mix(in srgb, var(--primary) 14%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 36%, var(--border));
      color: var(--primary);
    }}

    .drawer-toggle[aria-expanded="true"] .chevron-icon {{
      transform: rotate(180deg);
    }}

    /* Interactive iOS Date Switcher */
    .date-switcher-trigger:hover {{
      border-color: color-mix(in srgb, var(--primary) 40%, var(--border));
      color: var(--foreground);
    }}

    .date-switcher-trigger[aria-expanded="true"] {{
      background: color-mix(in srgb, var(--primary) 10%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 42%, var(--border));
      color: var(--primary);
    }}

    .date-switcher-trigger[aria-expanded="true"] .date-chevron-icon {{
      transform: rotate(180deg);
    }}

    /* Interactive iOS Navigation Title Menu */
    .feed-switcher-trigger:hover {{
      background: color-mix(in srgb, var(--foreground) 5%, transparent);
    }}

    .feed-switcher-trigger[aria-expanded="true"] {{
      background: color-mix(in srgb, var(--primary) 8%, transparent);
    }}

    .feed-switcher-trigger[aria-expanded="true"] .feed-chevron-pill {{
      background: color-mix(in srgb, var(--primary) 15%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 40%, var(--border));
      color: var(--primary);
    }}

    .feed-switcher-trigger[aria-expanded="true"] .feed-chevron-icon {{
      transform: rotate(180deg);
    }}

    .ios-popover-menu {{
      box-shadow: 0 12px 30px color-mix(in srgb, var(--foreground) 14%, transparent);
    }}

    .feed-option[aria-checked="true"],
    .date-option[aria-checked="true"] {{
      background: color-mix(in srgb, var(--primary) 11%, transparent);
    }}

    .feed-option[aria-checked="false"]:hover,
    .date-option[aria-checked="false"]:hover {{
      background: color-mix(in srgb, var(--foreground) 5%, transparent);
    }}

    .feed-option[aria-checked="true"] .feed-option-icon {{
      background: color-mix(in srgb, var(--primary) 16%, var(--card));
      border-color: color-mix(in srgb, var(--primary) 35%, var(--border));
      color: var(--primary);
    }}

    .feed-option[aria-checked="false"] .feed-option-icon {{
      background: var(--content);
      border-color: var(--card-border);
      color: var(--muted-foreground);
    }}

    .feed-option[aria-checked="true"] .feed-option-check,
    .date-option[aria-checked="true"] .date-option-check {{
      opacity: 1;
    }}

    .feed-option[aria-checked="false"] .feed-option-check,
    .date-option[aria-checked="false"] .date-option-check {{
      opacity: 0;
    }}

    .storage-pill-ok {{
      background: var(--content);
      border-color: var(--card-border);
      color: var(--muted-foreground);
    }}

    .storage-pill-warning {{
      background: color-mix(in srgb, var(--warning) 14%, var(--card));
      border-color: color-mix(in srgb, var(--warning) 36%, var(--border));
      color: var(--warning);
    }}

    .copy-sync-btn[data-copied="true"] {{
      background: color-mix(in srgb, var(--success) 15%, var(--card));
      border-color: color-mix(in srgb, var(--success) 40%, var(--border));
      color: var(--success);
    }}

    .no-scrollbar::-webkit-scrollbar {{
      display: none;
    }}
    .no-scrollbar {{
      -ms-overflow-style: none;
      scrollbar-width: none;
    }}
  </style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased m-0 p-0">
  <div class="w-full max-w-2xl mx-auto px-4 sm:px-6 py-6 sm:py-8 space-y-5 min-w-0">

    <!-- iOS Today Editorial Header -->
    <header class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <!-- Interactive iOS 7-Day Date Switcher -->
        <div id="date-switcher-wrap" class="relative min-w-0 max-w-full">
          <button id="date-switcher-btn"
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded="false"
                  aria-controls="date-switcher-menu"
                  class="date-switcher-trigger inline-flex items-center gap-1.5 max-w-full px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold uppercase tracking-widest text-[var(--muted-foreground)] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
            <span class="text-[var(--primary)] inline-flex shrink-0" aria-hidden="true">{SVG_CALENDAR}</span>
            <span id="header-date" class="whitespace-normal break-normal leading-snug text-left">{esc(initial_display_upper)}</span>
            <span class="inline-flex shrink-0 opacity-80" aria-hidden="true">{SVG_DATE_CHEVRON}</span>
          </button>

          <!-- Floating iOS Date Switcher Popover -->
          <div id="date-switcher-menu"
               role="menu"
               aria-labelledby="date-switcher-btn"
               class="ios-popover-menu hidden absolute left-0 top-full mt-2 z-40 w-[min(320px,calc(100vw-2rem))] sm:w-80 rounded-2xl bg-[var(--card)] border border-[var(--border)] p-1.5 space-y-1">
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2 max-w-full min-w-0">
          <!-- Daily Progress Pill -->
          <div id="progress-pill" class="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-medium text-[var(--muted-foreground)] tabular-nums shrink-0">
            <span id="progress-dot" class="w-2 h-2 rounded-full bg-[var(--primary)] shrink-0" aria-hidden="true"></span>
            <span id="progress-text">0 of {initial_ai["total_stories"]} read</span>
          </div>

          <!-- Weekly Coverage Pill (shown in Weekly Conclusion view) -->
          <div id="weekly-coverage-pill" class="hidden inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold text-[var(--primary)] tabular-nums shrink-0">
            <span class="inline-flex shrink-0" aria-hidden="true">{SVG_WEEKLY}</span>
            <span id="weekly-coverage-text">{esc(weekly_short_range)}</span>
          </div>
          <button id="lang-toggle-btn"
                  type="button"
                  data-i18n-aria-label="langToggleAria"
                  aria-label="Switch display language"
                  class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:border-[var(--primary)] transition-colors cursor-pointer whitespace-nowrap shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
            <span id="lang-toggle-label">日本語</span>
          </button>{standalone_theme_btn}
        </div>
      </div>

      <div class="space-y-1">
        <!-- Interactive iOS Navigation Title Menu -->
        <div id="feed-switcher-wrap" class="relative block w-full">
          <h1 class="m-0 w-full">
            <button id="feed-switcher-btn"
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded="false"
                    aria-controls="feed-switcher-menu"
                    class="feed-switcher-trigger group inline-flex items-center gap-2.5 max-w-full px-2.5 py-1.5 rounded-2xl text-left text-2xl sm:text-4xl font-extrabold leading-tight tracking-tight text-[var(--foreground)] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
              <span id="feed-switcher-title" class="leading-tight whitespace-normal break-normal">{esc(initial_ai["label"])}</span>
              <span class="feed-chevron-pill inline-flex items-center justify-center w-7 h-7 sm:w-8 sm:h-8 rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--muted-foreground)] group-hover:text-[var(--foreground)] group-hover:border-[var(--primary)] transition-all shrink-0" aria-hidden="true">
                {SVG_MENU_CHEVRON}
              </span>
            </button>
          </h1>

          <!-- Floating iOS Feed Switcher Popover -->
          <div id="feed-switcher-menu"
               role="menu"
               aria-labelledby="feed-switcher-btn"
               class="ios-popover-menu hidden absolute left-0 top-full mt-2 z-30 w-[min(320px,calc(100vw-2rem))] sm:w-80 rounded-2xl bg-[var(--card)] border border-[var(--border)] p-1.5 space-y-1">
            <button type="button"
                    role="menuitemradio"
                    aria-checked="true"
                    data-feed-option="ai"
                    class="feed-option w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
              <span class="feed-option-icon inline-flex items-center justify-center w-8 h-8 rounded-xl border shrink-0 transition-colors" aria-hidden="true">
                {SVG_AI_SPARK}
              </span>
              <span class="flex-1 min-w-0">
                <span class="flex items-center flex-wrap gap-2">
                  <span data-i18n="feedAi" class="text-sm font-semibold text-[var(--foreground)] whitespace-normal break-normal leading-snug">AI Briefing</span>
                  <span id="menu-count-ai" class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold tabular-nums text-[var(--muted-foreground)] shrink-0">{initial_ai["total_stories"]}</span>
                </span>
                <span data-i18n="feedAiDesc" class="block text-xs text-[var(--muted-foreground)] whitespace-normal leading-snug mt-0.5">AI news tailored for newcomers</span>
              </span>
              <span class="feed-option-check text-[var(--primary)] shrink-0 transition-opacity" aria-hidden="true">
                {SVG_MENU_CHECK}
              </span>
            </button>

            <button type="button"
                    role="menuitemradio"
                    aria-checked="false"
                    data-feed-option="world"
                    class="feed-option w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
              <span class="feed-option-icon inline-flex items-center justify-center w-8 h-8 rounded-xl border shrink-0 transition-colors" aria-hidden="true">
                {SVG_GLOBE}
              </span>
              <span class="flex-1 min-w-0">
                <span class="flex items-center flex-wrap gap-2">
                  <span data-i18n="feedWorld" class="text-sm font-semibold text-[var(--foreground)] whitespace-normal break-normal leading-snug">World</span>
                  <span id="menu-count-world" class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold tabular-nums text-[var(--muted-foreground)] shrink-0">{initial_world["total_stories"]}</span>
                </span>
                <span data-i18n="feedWorldDesc" class="block text-xs text-[var(--muted-foreground)] whitespace-normal leading-snug mt-0.5">Top international news today</span>
              </span>
              <span class="feed-option-check text-[var(--primary)] shrink-0 transition-opacity" aria-hidden="true">
                {SVG_MENU_CHECK}
              </span>
            </button>

            <button type="button"
                    role="menuitemradio"
                    aria-checked="false"
                    data-feed-option="japan"
                    class="feed-option w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-left transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
              <span class="feed-option-icon inline-flex items-center justify-center w-8 h-8 rounded-xl border shrink-0 transition-colors" aria-hidden="true">
                {SVG_COMPASS}
              </span>
              <span class="flex-1 min-w-0">
                <span class="flex items-center flex-wrap gap-2">
                  <span data-i18n="feedJapan" class="text-sm font-semibold text-[var(--foreground)] whitespace-normal break-normal leading-snug">Japan</span>
                  <span id="menu-count-japan" class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold tabular-nums text-[var(--muted-foreground)] shrink-0">{initial_japan["total_stories"]}</span>
                </span>
                <span data-i18n="feedJapanDesc" class="block text-xs text-[var(--muted-foreground)] whitespace-normal leading-snug mt-0.5">Top domestic news in Japan</span>
              </span>
              <span class="feed-option-check text-[var(--primary)] shrink-0 transition-opacity" aria-hidden="true">
                {SVG_MENU_CHECK}
              </span>
            </button>{weekly_menu_option_html}
          </div>
        </div>

        <p class="text-sm text-[var(--muted-foreground)] leading-relaxed">
          <span id="header-greeting" class="font-semibold text-[var(--foreground)]">{esc(initial_ai["greeting"])}.</span>
          <span id="header-subtitle">{esc(initial_ai["subtitle"])}</span>
        </p>
      </div>

      <!-- Compact Reading Summary Strip + Progress Hairline (Daily views only) -->
      <div id="daily-summary-strip" class="space-y-2.5 pt-0.5">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="inline-flex flex-wrap items-center gap-x-2.5 gap-y-1 text-xs font-medium text-[var(--muted-foreground)] tabular-nums">
            <span id="summary-stories">{initial_ai["total_stories"]} {initial_story_word}</span>
            <span aria-hidden="true">&middot;</span>
            <span id="summary-read-time">~{initial_ai["total_read_min"]} min read</span>
            <span aria-hidden="true">&middot;</span>
            <span id="summary-hot">{initial_ai["hot_count"]} Hot</span>
            <span id="summary-advanced-sep" aria-hidden="true">&middot;</span>
            <span id="summary-advanced">{initial_ai["advanced_count"]} Advanced</span>
          </div>

          <div class="flex items-center gap-2">
            <button id="toggle-hide-read" type="button"
                    class="toggle-pill inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--card)] text-xs font-medium text-[var(--muted-foreground)] cursor-pointer transition-colors"
                    aria-pressed="false">
              <span data-i18n="hideRead">Hide read</span>
            </button>
            <button id="toggle-expand-all" type="button"
                    class="toggle-pill inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-[var(--border)] bg-[var(--card)] text-xs font-medium text-[var(--muted-foreground)] cursor-pointer transition-colors"
                    aria-pressed="false">
              <span id="expand-all-label">Expand details</span>
            </button>
          </div>
        </div>

        <div class="w-full h-1.5 rounded-full bg-[var(--content)] overflow-hidden" role="progressbar" aria-label="Reading progress" aria-valuemin="0" aria-valuemax="{initial_ai['total_stories']}" aria-valuenow="0" id="progress-bar-wrap">
          <div id="progress-bar-fill" class="h-full rounded-full bg-[var(--primary)] transition-all duration-300" style="width: 0%;"></div>
        </div>
      </div>
    </header>

    <!-- Weekly Conclusion Quick-Jump Pill Banner (Newest Date only, dismissible) -->
    <div id="weekly-banner" class="weekly-banner {weekly_banner_hidden_cls} rounded-2xl border p-1.5 flex items-center justify-between gap-1.5">
      <button id="weekly-banner-btn"
              type="button"
              class="weekly-banner-btn flex-1 min-w-0 flex items-center justify-between gap-2 px-3 py-2 rounded-xl text-left text-xs font-semibold text-[var(--primary)] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
        <span class="inline-flex items-center gap-2 min-w-0">
          <span class="inline-flex shrink-0" aria-hidden="true">{SVG_WEEKLY}</span>
          <span id="weekly-banner-text" class="whitespace-normal break-words leading-snug">Weekly Conclusion ready ({esc(weekly_short_range)})</span>
        </span>
        <span class="inline-flex shrink-0" aria-hidden="true">{SVG_ARROW_RIGHT}</span>
      </button>
      <button id="weekly-banner-dismiss"
              type="button"
              aria-label="Dismiss Weekly Conclusion banner"
              class="inline-flex items-center justify-center w-8 h-8 rounded-xl text-[var(--muted-foreground)] hover:text-[var(--foreground)] transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
        {SVG_CLOSE}
      </button>
    </div>

    <!-- Today's Pulse Card -->
    <section id="pulse-card" class="pulse-card {pulse_hidden_cls} rounded-3xl border p-4 sm:p-5 space-y-1.5" aria-label="Today's Pulse">
      <div class="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[var(--primary)]">
        {SVG_PULSE}
        <span id="pulse-heading">Today&rsquo;s Pulse</span>
      </div>
      <p id="pulse-text" class="text-sm sm:text-[15px] leading-relaxed text-[var(--foreground)] break-words">
        {esc(initial_ai["hot_theme_summary"])}
      </p>
    </section>

    <!-- iOS Segmented Filter Bar (Daily views only) -->
    <nav id="filter-bar" aria-label="Filter stories" class="w-full overflow-x-auto no-scrollbar">
      <div class="inline-flex sm:flex items-center gap-0.5 sm:gap-1 p-1 rounded-2xl bg-[var(--content)] border border-[var(--border)] min-w-full sm:w-full">
        <button type="button" data-filter="all" aria-pressed="true"
                class="segment-btn flex-1 inline-flex items-center justify-center gap-1 sm:gap-1.5 px-2 sm:px-3.5 py-2 rounded-xl border text-xs font-semibold whitespace-nowrap transition-all cursor-pointer">
          <span data-i18n="filterAll">All</span>
          <span id="filter-count-all" class="opacity-75 tabular-nums">{initial_ai["total_stories"]}</span>
        </button>
        <button type="button" data-filter="hot" aria-pressed="false"
                class="segment-btn flex-1 inline-flex items-center justify-center gap-1 sm:gap-1.5 px-2 sm:px-3.5 py-2 rounded-xl border text-xs font-semibold whitespace-nowrap transition-all cursor-pointer">
          <span class="text-[var(--error)] inline-flex">{SVG_FLAME}</span>
          <span data-i18n="filterHot">Hot Topic</span>
          <span id="filter-count-hot" class="opacity-75 tabular-nums">{initial_ai["hot_count"]}</span>
        </button>
        <button type="button" data-filter="beginner" aria-pressed="false"
                class="segment-btn flex-1 inline-flex items-center justify-center gap-1 sm:gap-1.5 px-2 sm:px-3.5 py-2 rounded-xl border text-xs font-semibold whitespace-nowrap transition-all cursor-pointer">
          <span class="text-[var(--success)] inline-flex">{SVG_SPARKLE}</span>
          <span data-i18n="filterBeginner">Beginner</span>
          <span id="filter-count-beginner" class="opacity-75 tabular-nums">{initial_ai["beginner_count"]}</span>
        </button>
        <button type="button" data-filter="advanced" aria-pressed="false"
                class="segment-btn flex-1 inline-flex items-center justify-center gap-1 sm:gap-1.5 px-2 sm:px-3.5 py-2 rounded-xl border text-xs font-semibold whitespace-nowrap transition-all cursor-pointer">
          <span class="text-[var(--primary)] inline-flex">{SVG_GRADUATION}</span>
          <span data-i18n="filterAdvanced">Advanced</span>
          <span id="filter-count-advanced" class="opacity-75 tabular-nums">{initial_ai["advanced_count"]}</span>
        </button>
      </div>
    </nav>

    <!-- Dynamic Daily Story Feed Container -->
    <main id="story-list" class="space-y-4" aria-live="polite"></main>

    <!-- Dynamic Weekly Conclusion View Container -->
    <section id="weekly-panel" class="hidden space-y-5" aria-label="Weekly Conclusion"></section>

    <!-- Empty Filter State -->
    <div id="empty-state" class="hidden rounded-3xl bg-[var(--card)] border border-[var(--border)] p-8 text-center space-y-3">
      <p id="empty-state-title" class="text-base font-semibold text-[var(--foreground)]">You&rsquo;re all caught up here</p>
      <p id="empty-state-desc" class="text-sm text-[var(--muted-foreground)]">No stories match the current filter.</p>
      <button id="reset-filters-btn" type="button"
              data-i18n="showAllStories"
              class="inline-flex items-center justify-center px-4 py-2 rounded-full bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold cursor-pointer hover:opacity-90 transition-opacity">
        Show All Stories
      </button>
    </div>

    <!-- Minimal Editorial Footer -->
    <footer class="pt-3 pb-4 border-t border-[var(--card-border)] space-y-3 text-xs text-[var(--muted-foreground)]">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span><span id="footer-meta">{esc(initial_ai["footer_meta"])}</span><span id="footer-source">Curated from Hacker News</span></span>
        <button id="clear-read-btn" type="button" data-i18n="resetReadProgress" class="hidden text-[var(--link)] hover:underline cursor-pointer font-medium">
          Reset read progress
        </button>
      </div>
      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div id="storage-status-pill"
             role="status"
             aria-live="polite"
             class="storage-pill-ok inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border text-xs font-medium leading-snug max-w-full">
          <span id="storage-status-dot" class="w-2 h-2 rounded-full bg-[var(--success)] shrink-0" aria-hidden="true"></span>
          <span id="storage-status-text" class="whitespace-normal break-words">Saved locally &middot; Copy Read Sync</span>
        </div>
        <button id="copy-read-sync-btn"
                type="button"
                data-copied="false"
                class="copy-sync-btn inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)] text-xs font-semibold hover:border-[var(--primary)] hover:text-[var(--primary)] transition-colors cursor-pointer shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">
          {SVG_COPY}
          <span id="copy-read-sync-label">Copy Read Progress</span>
        </button>
      </div>
    </footer>
  </div>

  {standalone_gist_modal}<!-- Single Sanitized Archive & Weekly Payload -->
  <script id="briefing-data" type="application/json">{payload_json}</script>

  <script>
    (function () {{
      var ICONS = {icons_js_json};
      var I18N = {i18n_js_json};
      var LANG_KEY = "hn_briefing_lang";
      var MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
      var MONTHS_FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
      var DAYS_EN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
      var DAYS_JA = ["\u65e5", "\u6708", "\u706b", "\u6c34", "\u6728", "\u91d1", "\u571f"];

      var activeLang = "en";
      try {{
        var savedLang = window.localStorage.getItem(LANG_KEY);
        if (savedLang === "ja" || savedLang === "en") activeLang = savedLang;
      }} catch (_) {{}}
      document.documentElement.lang = activeLang;

      function t(key, vars) {{
        var dict = I18N[activeLang] || I18N.en;
        var raw = (dict && dict[key] !== undefined) ? dict[key] : ((I18N.en && I18N.en[key] !== undefined) ? I18N.en[key] : key);
        if (!vars) return raw;
        return String(raw).replace(/\\{{([a-zA-Z0-9_]+)\\}}/g, function (_, k) {{
          return vars[k] !== undefined && vars[k] !== null ? String(vars[k]) : "";
        }});
      }}

      function parseIsoYmd(isoDate) {{
        if (typeof isoDate !== "string") return null;
        var m = /^(\\d{{4}})-(\\d{{2}})-(\\d{{2}})$/.exec(isoDate.trim());
        if (!m) return null;
        var y = parseInt(m[1], 10);
        var mo = parseInt(m[2], 10);
        var d = parseInt(m[3], 10);
        if (mo < 1 || mo > 12 || d < 1 || d > 31) return null;
        var dt = new Date(Date.UTC(y, mo - 1, d));
        return {{ y: y, m: mo, d: d, wd: dt.getUTCDay() }};
      }}

      function formatHeaderDate(isoDate) {{
        var p = parseIsoYmd(isoDate);
        if (!p) return String(isoDate || "").toUpperCase();
        if (activeLang === "ja") {{
          return p.m + "\u6708" + p.d + "\u65e5\uff08" + DAYS_JA[p.wd] + "\uff09";
        }}
        return (DAYS_EN[p.wd] + ", " + MONTHS_FULL[p.m - 1] + " " + p.d).toUpperCase();
      }}

      function formatMenuDate(isoDate, isLatest) {{
        var p = parseIsoYmd(isoDate);
        var base = "";
        if (!p) {{
          base = String(isoDate || "");
        }} else if (activeLang === "ja") {{
          base = p.m + "\u6708" + p.d + "\u65e5\uff08" + DAYS_JA[p.wd] + "\uff09";
        }} else {{
          base = DAYS_EN[p.wd] + ", " + MONTHS_FULL[p.m - 1] + " " + p.d;
        }}
        return isLatest ? (base + t("todaySuffix")) : base;
      }}

      function formatWeeklyRange(weeklyObj) {{
        if (!weeklyObj) return "";
        var days = Array.isArray(weeklyObj.days_covered) ? weeklyObj.days_covered.filter(Boolean).slice().sort() : [];
        if (days.length > 0) {{
          var first = parseIsoYmd(days[0]);
          var last = parseIsoYmd(days[days.length - 1]);
          if (first && last) {{
            if (activeLang === "ja") {{
              var a = first.m + "\u6708" + first.d + "\u65e5";
              var b = last.m + "\u6708" + last.d + "\u65e5";
              return a === b ? a : (a + "\u301c" + b);
            }}
            var ea = MONTHS_SHORT[first.m - 1] + " " + first.d;
            var eb = MONTHS_SHORT[last.m - 1] + " " + last.d;
            return ea === eb ? ea : (ea + " \u2013 " + eb);
          }}
        }}
        return weeklyObj.short_range || weeklyObj.date_range || "";
      }}

      function formatGeneratedMeta(isoTs) {{
        if (typeof isoTs !== "string" || !isoTs.trim()) return "";
        var d = new Date(isoTs.trim());
        if (isNaN(d.getTime())) return "";
        var locale = activeLang === "ja" ? "ja-JP" : "en-US";
        try {{
          var formatted = d.toLocaleString(locale, {{
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false
          }});
          return t("updatedMeta", {{ ts: formatted }});
        }} catch (_) {{
          return "";
        }}
      }}

      var refreshThemeUI = null;
      var refreshGistUI = null;

      var payloadEl = document.getElementById("briefing-data");
      var DATA = {{ defaultDate: "today", defaultFeed: "ai", days: [], weekly: null, persisted_read: {{}} }};
      if (payloadEl && payloadEl.textContent) {{
        try {{
          DATA = JSON.parse(payloadEl.textContent);
        }} catch (_) {{
          DATA = {{ defaultDate: "today", defaultFeed: "ai", days: [], weekly: null, persisted_read: {{}} }};
        }}
      }}

      var DAYS = Array.isArray(DATA.days) ? DATA.days : [];
      var WEEKLY = DATA.weekly && typeof DATA.weekly === "object" ? DATA.weekly : null;
      var PERSISTED_READ = DATA.persisted_read && typeof DATA.persisted_read === "object" ? DATA.persisted_read : Object.create(null);
      var dayMap = Object.create(null);
      DAYS.forEach(function (d) {{
        if (d && d.date) dayMap[d.date] = d;
      }});

      var activeDate = DATA.defaultDate && dayMap[DATA.defaultDate]
        ? DATA.defaultDate
        : (DAYS[0] ? DAYS[0].date : "today");
      var activeFeed = "ai";
      var lastDailyFeed = "ai";
      var activeFilter = "all";
      var hideRead = false;
      var allExpanded = false;
      var weeklyBannerDismissed = false;

      // Read sets keyed by storage_key ("hn_ai_briefing_read_<date>" / "hn_world_briefing_read_<date>" / "hn_japan_briefing_read_<date>")
      var readSetsByStorageKey = Object.create(null);

      function escapeHtml(value) {{
        if (value === null || value === undefined) return "";
        return String(value)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
      }}

      function safeHttpUrl(url, fallback) {{
        var fb = (fallback === undefined || fallback === null) ? "#" : fallback;
        if (typeof url !== "string") return fb;
        var cleaned = url.trim();
        if (!cleaned) return fb;
        if (/^https?:\\/\\/\\S+/i.test(cleaned)) {{
          return cleaned;
        }}
        return fb;
      }}

      function formatNumber(n) {{
        var num = Number(n);
        if (!isFinite(num)) return "0";
        try {{
          return num.toLocaleString("en-US");
        }} catch (_) {{
          return String(num);
        }}
      }}

      function formatShortIsoDate(isoDate) {{
        var p = parseIsoYmd(isoDate);
        if (!p) return typeof isoDate === "string" ? isoDate : "";
        if (activeLang === "ja") return p.m + "/" + p.d;
        return MONTHS_SHORT[p.m - 1] + " " + p.d;
      }}

      function canUseLocalStorage() {{
        try {{
          var testKey = "__hn_briefing_storage_test__";
          window.localStorage.setItem(testKey, "1");
          var checkVal = window.localStorage.getItem(testKey);
          window.localStorage.removeItem(testKey);
          return checkVal === "1";
        }} catch (_) {{
          return false;
        }}
      }}

      var localStorageAvailable = canUseLocalStorage();

      function getReadSet(storageKey) {{
        if (!readSetsByStorageKey[storageKey]) {{
          var set = new Set();
          var persistedList = PERSISTED_READ[storageKey];
          if (Array.isArray(persistedList)) {{
            persistedList.forEach(function (id) {{
              if (id !== null && id !== undefined && String(id).trim() !== "") {{
                set.add(String(id));
              }}
            }});
          }}
          if (localStorageAvailable) {{
            try {{
              var raw = window.localStorage.getItem(storageKey);
              if (raw) {{
                var parsed = JSON.parse(raw);
                if (Array.isArray(parsed)) {{
                  parsed.forEach(function (id) {{
                    if (id !== null && id !== undefined && String(id).trim() !== "") {{
                      set.add(String(id));
                    }}
                  }});
                }}
              }}
            }} catch (_) {{
              // localStorage unavailable; stay in memory.
            }}
          }}
          readSetsByStorageKey[storageKey] = set;
        }}
        return readSetsByStorageKey[storageKey];
      }}

      function saveReadSet(storageKey) {{
        var set = getReadSet(storageKey);
        if (!localStorageAvailable) return;
        try {{
          if (set.size === 0) {{
            window.localStorage.removeItem(storageKey);
          }} else {{
            window.localStorage.setItem(storageKey, JSON.stringify(Array.from(set)));
          }}
        }} catch (_) {{
          // Ignore storage quota or security errors.
        }}
      }}

      function getCurrentDay() {{
        return dayMap[activeDate] || DAYS[0] || null;
      }}

      function getFeedObj(dateSlug, feedKey) {{
        var day = dayMap[dateSlug];
        if (!day || !day.feeds) return null;
        return day.feeds[feedKey] || null;
      }}

      function countValidRead(feedObj) {{
        if (!feedObj || !Array.isArray(feedObj.stories)) return 0;
        var set = getReadSet(feedObj.storage_key);
        var count = 0;
        for (var i = 0; i < feedObj.stories.length; i += 1) {{
          if (set.has(String(feedObj.stories[i].id))) count += 1;
        }}
        return count;
      }}

      // Pre-load read state for any persisted keys and all archived days & both feeds
      Object.keys(PERSISTED_READ).forEach(function (storageKey) {{
        if (storageKey) getReadSet(storageKey);
      }});
      DAYS.forEach(function (day) {{
        if (day && day.feeds) {{
          ["ai", "world", "japan"].forEach(function (fk) {{
            if (day.feeds[fk]) getReadSet(day.feeds[fk].storage_key);
          }});
        }}
      }});

      // DOM refs
      var dateWrap = document.getElementById("date-switcher-wrap");
      var dateBtn = document.getElementById("date-switcher-btn");
      var dateMenu = document.getElementById("date-switcher-menu");
      var headerDate = document.getElementById("header-date");

      var switcherWrap = document.getElementById("feed-switcher-wrap");
      var switcherBtn = document.getElementById("feed-switcher-btn");
      var switcherTitle = document.getElementById("feed-switcher-title");
      var switcherMenu = document.getElementById("feed-switcher-menu");
      var feedOptions = Array.prototype.slice.call(document.querySelectorAll(".feed-option"));
      var menuCountAi = document.getElementById("menu-count-ai");
      var menuCountWorld = document.getElementById("menu-count-world");
      var menuCountJapan = document.getElementById("menu-count-japan");

      var headerGreeting = document.getElementById("header-greeting");
      var headerSubtitle = document.getElementById("header-subtitle");
      var dailySummaryStrip = document.getElementById("daily-summary-strip");
      var summaryStories = document.getElementById("summary-stories");
      var summaryReadTime = document.getElementById("summary-read-time");
      var summaryHot = document.getElementById("summary-hot");
      var summaryAdvanced = document.getElementById("summary-advanced");
      var summaryAdvancedSep = document.getElementById("summary-advanced-sep");
      var footerSource = document.getElementById("footer-source");

      var progressPill = document.getElementById("progress-pill");
      var progressText = document.getElementById("progress-text");
      var progressFill = document.getElementById("progress-bar-fill");
      var progressWrap = document.getElementById("progress-bar-wrap");
      var progressDot = document.getElementById("progress-dot");

      var weeklyCoveragePill = document.getElementById("weekly-coverage-pill");
      var weeklyCoverageText = document.getElementById("weekly-coverage-text");
      var weeklyBanner = document.getElementById("weekly-banner");
      var weeklyBannerBtn = document.getElementById("weekly-banner-btn");
      var weeklyBannerDismiss = document.getElementById("weekly-banner-dismiss");

      var pulseCard = document.getElementById("pulse-card");
      var pulseHeading = document.getElementById("pulse-heading");
      var pulseText = document.getElementById("pulse-text");

      var filterBar = document.getElementById("filter-bar");
      var filterButtons = Array.prototype.slice.call(document.querySelectorAll(".segment-btn"));
      var filterCountAll = document.getElementById("filter-count-all");
      var filterCountHot = document.getElementById("filter-count-hot");
      var filterCountBeginner = document.getElementById("filter-count-beginner");
      var filterCountAdvanced = document.getElementById("filter-count-advanced");

      var storyList = document.getElementById("story-list");
      var weeklyPanel = document.getElementById("weekly-panel");
      var emptyState = document.getElementById("empty-state");
      var emptyStateTitle = document.getElementById("empty-state-title");
      var emptyStateDesc = document.getElementById("empty-state-desc");
      var hideReadBtn = document.getElementById("toggle-hide-read");
      var expandAllBtn = document.getElementById("toggle-expand-all");
      var expandAllLabel = document.getElementById("expand-all-label");
      var clearReadBtn = document.getElementById("clear-read-btn");
      var resetFiltersBtn = document.getElementById("reset-filters-btn");
      var footerMeta = document.getElementById("footer-meta");
      var storageStatusPill = document.getElementById("storage-status-pill");
      var storageStatusDot = document.getElementById("storage-status-dot");
      var storageStatusText = document.getElementById("storage-status-text");
      var copyReadSyncBtn = document.getElementById("copy-read-sync-btn");
      var copyReadSyncLabel = document.getElementById("copy-read-sync-label");
      var langToggleBtn = document.getElementById("lang-toggle-btn");
      var langToggleLabel = document.getElementById("lang-toggle-label");
      var menuRangeWeekly = document.getElementById("menu-range-weekly");
      var weeklyBannerText = document.getElementById("weekly-banner-text");
      var copyResetTimer = null;

      function applyStaticI18n() {{
        var nodes = document.querySelectorAll("[data-i18n]");
        for (var i = 0; i < nodes.length; i += 1) {{
          var key = nodes[i].getAttribute("data-i18n");
          if (key) nodes[i].textContent = t(key);
        }}
        var phNodes = document.querySelectorAll("[data-i18n-placeholder]");
        for (var j = 0; j < phNodes.length; j += 1) {{
          var pKey = phNodes[j].getAttribute("data-i18n-placeholder");
          if (pKey) phNodes[j].setAttribute("placeholder", t(pKey));
        }}
        var ariaNodes = document.querySelectorAll("[data-i18n-aria-label]");
        for (var k = 0; k < ariaNodes.length; k += 1) {{
          var aKey = ariaNodes[k].getAttribute("data-i18n-aria-label");
          if (aKey) ariaNodes[k].setAttribute("aria-label", t(aKey));
        }}
        if (langToggleLabel) langToggleLabel.textContent = t("langToggleLabel");
        if (copyReadSyncLabel && (!copyReadSyncBtn || copyReadSyncBtn.getAttribute("data-copied") !== "true")) {{
          copyReadSyncLabel.textContent = t("copyReadProgress");
        }}
        if (WEEKLY) {{
          var rangeStr = formatWeeklyRange(WEEKLY);
          if (menuRangeWeekly) menuRangeWeekly.textContent = rangeStr;
          if (weeklyCoverageText) weeklyCoverageText.textContent = rangeStr || t("feedWeekly");
          if (weeklyBannerText) weeklyBannerText.textContent = t("weeklyBannerReady", {{ range: rangeStr }});
        }}
        if (expandAllLabel) {{
          expandAllLabel.textContent = allExpanded ? t("collapseDetails") : t("expandDetails");
        }}
      }}

      function updateStorageStatusUI() {{
        if (!storageStatusPill || !storageStatusText) return;
        if (localStorageAvailable) {{
          storageStatusPill.classList.remove("storage-pill-warning");
          storageStatusPill.classList.add("storage-pill-ok");
          if (storageStatusDot) {{
            storageStatusDot.style.backgroundColor = "var(--success)";
          }}
          storageStatusText.textContent = t("storageSavedLocal");
        }} else {{
          storageStatusPill.classList.remove("storage-pill-ok");
          storageStatusPill.classList.add("storage-pill-warning");
          if (storageStatusDot) {{
            storageStatusDot.style.backgroundColor = "var(--warning)";
          }}
          storageStatusText.textContent = t("storageSessionOnly");
        }}
      }}

      function buildReadSyncPayload() {{
        var byKey = Object.create(null);
        var keys = Object.keys(readSetsByStorageKey).sort();
        keys.forEach(function (storageKey) {{
          var set = readSetsByStorageKey[storageKey];
          if (set && set.size > 0) {{
            byKey[storageKey] = Array.from(set);
          }}
        }});
        return JSON.stringify({{ by_storage_key: byKey }});
      }}

      function fallbackCopyText(text) {{
        try {{
          var ta = document.createElement("textarea");
          ta.value = text;
          ta.setAttribute("readonly", "");
          ta.style.position = "fixed";
          ta.style.top = "0";
          ta.style.left = "0";
          ta.style.width = "1px";
          ta.style.height = "1px";
          ta.style.opacity = "0";
          ta.style.pointerEvents = "none";
          document.body.appendChild(ta);
          ta.focus();
          ta.select();
          var ok = document.execCommand("copy");
          document.body.removeChild(ta);
          return Boolean(ok);
        }} catch (_) {{
          return false;
        }}
      }}

      function showCopyFeedback(copied) {{
        if (!copyReadSyncBtn || !copyReadSyncLabel) return;
        if (copyResetTimer) {{
          window.clearTimeout(copyResetTimer);
          copyResetTimer = null;
        }}
        if (copied) {{
          copyReadSyncBtn.setAttribute("data-copied", "true");
          copyReadSyncLabel.textContent = t("copyCopied");
        }} else {{
          copyReadSyncBtn.setAttribute("data-copied", "false");
          copyReadSyncLabel.textContent = t("copyUnavailable");
        }}
        copyResetTimer = window.setTimeout(function () {{
          if (copyReadSyncBtn) copyReadSyncBtn.setAttribute("data-copied", "false");
          if (copyReadSyncLabel) copyReadSyncLabel.textContent = t("copyReadProgress");
          copyResetTimer = null;
        }}, 3500);
      }}

      // Menu open/close helpers (opening one closes the other)
      function isFeedMenuOpen() {{
        return Boolean(switcherBtn && switcherBtn.getAttribute("aria-expanded") === "true");
      }}

      function isDateMenuOpen() {{
        return Boolean(dateBtn && dateBtn.getAttribute("aria-expanded") === "true");
      }}

      function setFeedMenuOpen(isOpen) {{
        if (!switcherBtn || !switcherMenu) return;
        if (isOpen) setDateMenuOpen(false);
        switcherBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        if (isOpen) {{
          switcherMenu.classList.remove("hidden");
        }} else {{
          switcherMenu.classList.add("hidden");
        }}
      }}

      function setDateMenuOpen(isOpen) {{
        if (!dateBtn || !dateMenu) return;
        if (isOpen) {{
          setFeedMenuOpen(false);
          renderDateMenu();
        }}
        dateBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");
        if (isOpen) {{
          dateMenu.classList.remove("hidden");
        }} else {{
          dateMenu.classList.add("hidden");
        }}
      }}

      function renderDateMenu() {{
        if (!dateMenu) return;
        var feedForCounts = activeFeed === "weekly" ? lastDailyFeed : activeFeed;
        var htmlParts = DAYS.map(function (day) {{
          var feedObj = day.feeds ? day.feeds[feedForCounts] : null;
          var total = feedObj ? feedObj.total_stories : 0;
          var readCount = countValidRead(feedObj);
          var isSelected = day.date === activeDate && activeFeed !== "weekly";
          var labelText = formatMenuDate(day.date, day.is_latest);
          var doneCls = total > 0 && readCount >= total ? "badge-read-done" : "bg-[var(--content)] border-[var(--card-border)] text-[var(--muted-foreground)]";
          var readBadge = total > 0 ? t("dateReadBadge", {{ r: readCount, t: total }}) : t("noStoriesBadge");

          return (
            '<button type="button"' +
            ' role="menuitemradio"' +
            ' aria-checked="' + (isSelected ? "true" : "false") + '"' +
            ' data-date-option="' + escapeHtml(day.date) + '"' +
            ' class="date-option w-full flex items-center justify-between gap-2.5 px-3 py-2.5 rounded-xl text-left transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">' +
            '  <span class="flex-1 min-w-0">' +
            '    <span class="block text-sm font-semibold text-[var(--foreground)] whitespace-normal break-normal leading-snug">' + escapeHtml(labelText) + '</span>' +
            '    <span class="mt-1 inline-flex items-center px-2 py-0.5 rounded-full border text-xs font-semibold tabular-nums ' + doneCls + '">' + escapeHtml(readBadge) + '</span>' +
            '  </span>' +
            '  <span class="date-option-check text-[var(--primary)] shrink-0 transition-opacity" aria-hidden="true">' + ICONS.menuCheck + '</span>' +
            '</button>'
          );
        }});
        dateMenu.innerHTML = htmlParts.join("");
      }}

      function formatPublishedLocal(iso) {{
        if (typeof iso !== "string" || !iso.trim()) return "";
        var d = new Date(iso.trim());
        if (isNaN(d.getTime())) return "";
        var locale = activeLang === "ja" ? "ja-JP" : "en-US";
        try {{
          return d.toLocaleString(locale, {{
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false
          }});
        }} catch (_) {{
          var hh = d.getHours() < 10 ? "0" + d.getHours() : String(d.getHours());
          var mm = d.getMinutes() < 10 ? "0" + d.getMinutes() : String(d.getMinutes());
          return MONTHS_SHORT[d.getMonth()] + " " + d.getDate() + ", " + hh + ":" + mm;
        }}
      }}

      function resolveStoryContent(story, feedLang, lang) {{
        var nativeLang = story.lang || feedLang || "en";
        var base = {{
          title: story.title || "",
          category: story.category || "",
          tldr: story.tldr || "",
          why_it_matters: story.why_it_matters || "",
          hn_takeaways: Array.isArray(story.hn_takeaways) ? story.hn_takeaways : [],
          jargon_buster: Array.isArray(story.jargon_buster) ? story.jargon_buster : [],
          originalTitle: null,
          isFallbackNative: false,
          nativeLang: nativeLang
        }};
        if (lang === nativeLang) return base;
        var tr = story.translations && story.translations[lang];
        if (!tr || typeof tr !== "object") {{
          base.isFallbackNative = true;
          return base;
        }}
        var trTitle = tr.title || base.title;
        return {{
          title: trTitle,
          category: tr.category || base.category,
          tldr: tr.tldr || base.tldr,
          why_it_matters: tr.why_it_matters || base.why_it_matters,
          hn_takeaways: (Array.isArray(tr.hn_takeaways) && tr.hn_takeaways.length > 0) ? tr.hn_takeaways : base.hn_takeaways,
          jargon_buster: (Array.isArray(tr.jargon_buster) && tr.jargon_buster.length > 0) ? tr.jargon_buster : base.jargon_buster,
          originalTitle: (tr.title && tr.title !== base.title) ? base.title : null,
          isFallbackNative: false,
          nativeLang: nativeLang
        }};
      }}

      function renderStoryBadges(story) {{
        var badges = [];
        if (story.source_type === "rss") {{
          if (story.is_hot) {{
            badges.push(
              '<span class="badge-hot inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold tracking-tight whitespace-nowrap">' +
              ICONS.flame + '<span>' + escapeHtml(t("badgeHot")) + '</span></span>'
            );
          }}
          return badges.join("");
        }}
        if (story.is_hot) {{
          badges.push(
            '<span class="badge-hot inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold tracking-tight whitespace-nowrap">' +
            ICONS.flame + '<span>' + escapeHtml(t("badgeHot")) + '</span></span>'
          );
        }}
        if (story.is_rising) {{
          badges.push(
            '<span class="badge-rising inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold tracking-tight whitespace-nowrap">' +
            ICONS.rising + '<span>' + escapeHtml(t("badgeRising")) + '</span></span>'
          );
        }}
        if (story.is_advanced) {{
          badges.push(
            '<span class="badge-advanced inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold tracking-tight whitespace-nowrap">' +
            ICONS.graduation + '<span>' + escapeHtml(t("badgeAdvanced")) + '</span></span>'
          );
        }} else {{
          badges.push(
            '<span class="badge-beginner inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold tracking-tight whitespace-nowrap">' +
            ICONS.sparkle + '<span>' + escapeHtml(t("badgeBeginner")) + '</span></span>'
          );
        }}
        return badges.join("");
      }}

      function renderStoryCardHtml(story, index, feedKey, dateSlug, isRead, feedLang) {{
        var storyId = String(story.id || ("story-" + (index + 1)));
        var rankNum = Number(story.rank) || (index + 1);
        var rankLabel = rankNum < 10 ? ("0" + rankNum) : String(rankNum);
        var isRss = story.source_type === "rss";
        var resolved = resolveStoryContent(story, feedLang, activeLang);
        var hnUrl = safeHttpUrl(story.hn_url, isRss ? "" : "https://news.ycombinator.com");
        var articleUrl = safeHttpUrl(story.url, hnUrl || "#");
        var domain = story.domain || (isRss ? "" : "news.ycombinator.com");
        var sourceLabel = isRss ? (story.source_name || domain) : domain;
        var publishedLabel = isRss ? formatPublishedLocal(story.published_at_iso) : "";
        var defaultCat = feedKey === "ai" ? "AI News" : (feedKey === "world" ? "World" : (feedKey === "japan" ? "\u56fd\u5185" : "Top Story"));
        var statsHtml = isRss
          ? (publishedLabel ? '      <span class="inline-flex items-center gap-1">' + ICONS.calendar + '<span>' + escapeHtml(publishedLabel) + '</span></span>' : '')
          : ('      <span class="inline-flex items-center gap-1">' + ICONS.arrowUp + '<span>' + escapeHtml(t("metaPoints", {{ n: formatNumber(story.points) }})) + '</span></span>' +
             '      <span class="inline-flex items-center gap-1">' + ICONS.chat + '<span>' + escapeHtml(t("metaComments", {{ n: formatNumber(story.comments_count) }})) + '</span></span>');
        var fallbackTagHtml = resolved.isFallbackNative
          ? '      <span class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-medium text-[var(--muted-foreground)] whitespace-nowrap">' + escapeHtml(resolved.nativeLang === "ja" ? t("fallbackNativeJa") : t("fallbackNativeEn")) + '</span>'
          : '';
        var category = resolved.category || defaultCat;
        var takeaways = resolved.hn_takeaways;
        var jargon = resolved.jargon_buster;
        var cardLangAttr = (resolved.isFallbackNative ? resolved.nativeLang : activeLang) === "ja" ? ' lang="ja"' : ' lang="en"';

        var drawerParts = [];
        if (takeaways.length > 0) {{
          var lis = takeaways.map(function (item) {{
            return (
              '<li class="px-3.5 py-2.5 text-sm leading-relaxed text-[var(--foreground)] flex items-start gap-2.5">' +
              '  <span class="mt-2 w-1.5 h-1.5 rounded-full bg-[var(--primary)] shrink-0" aria-hidden="true"></span>' +
              '  <span class="min-w-0 break-words">' + escapeHtml(item) + '</span>' +
              '</li>'
            );
          }}).join("");
          drawerParts.push(
            '<div class="space-y-2">' +
            '  <div class="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' +
            ICONS.users + '<span>' + escapeHtml(isRss ? t("keyContext") : t("hnCommunityTakeaways")) + '</span>' +
            '  </div>' +
            '  <ul class="rounded-2xl bg-[var(--content)] border border-[var(--card-border)] divide-y divide-[var(--card-border)] overflow-hidden">' +
            lis +
            '  </ul>' +
            '</div>'
          );
        }}

        if (jargon.length > 0) {{
          var rows = jargon.map(function (entry) {{
            return (
              '<div class="px-3.5 py-2.5">' +
              '  <dt class="text-sm font-semibold text-[var(--foreground)] break-words">' + escapeHtml(entry.term) + '</dt>' +
              '  <dd class="mt-0.5 text-sm leading-relaxed text-[var(--muted-foreground)] break-words">' + escapeHtml(entry.meaning) + '</dd>' +
              '</div>'
            );
          }}).join("");
          var jargonBoxCls = story.is_advanced ? "jargon-box-advanced" : "bg-[var(--content)] border-[var(--card-border)]";
          var jargonLabelCls = story.is_advanced ? "text-[var(--primary)]" : "text-[var(--muted-foreground)]";
          var jargonHeading = isRss ? t("keyTerms") : (feedKey === "ai" ? t("jargonHeadingAi") : t("jargonHeadingPlain"));
          drawerParts.push(
            '<div class="space-y-2">' +
            '  <div class="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider ' + jargonLabelCls + '">' +
            ICONS.book + '<span>' + escapeHtml(jargonHeading) + '</span>' +
            '  </div>' +
            '  <dl class="rounded-2xl border divide-y divide-[var(--card-border)] overflow-hidden ' + jargonBoxCls + '">' +
            rows +
            '  </dl>' +
            '</div>'
          );
        }}

        var drawerHtml = "";
        if (drawerParts.length > 0) {{
          var summaryBits = [];
          if (takeaways.length > 0) summaryBits.push(isRss ? t("drawerKeyContext", {{ n: takeaways.length }}) : t("drawerHnTakeaways", {{ n: takeaways.length }}));
          if (jargon.length > 0) summaryBits.push(isRss ? t("drawerKeyTerms", {{ n: jargon.length }}) : t("drawerJargonBuster", {{ n: jargon.length }}));
          var drawerLabel = summaryBits.map(escapeHtml).join(" &amp; ");
          var drawerId = "drawer-" + escapeHtml(dateSlug) + "-" + escapeHtml(feedKey) + "-" + index + "-" + escapeHtml(storyId);
          var jargonHint = (story.is_advanced && jargon.length > 0)
            ? '<span class="badge-advanced-subtle px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap">' + escapeHtml(t("glossary")) + '</span>'
            : "";
          drawerHtml = (
            '<div class="pt-1">' +
            '  <button type="button" class="drawer-toggle w-full flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-2xl bg-[var(--content)] border border-[var(--card-border)] text-left text-xs font-semibold text-[var(--foreground)] hover:border-[var(--border)] transition-colors cursor-pointer"' +
            ' aria-expanded="false" aria-controls="' + drawerId + '" data-drawer-target="' + drawerId + '">' +
            '    <span class="flex items-center flex-wrap gap-2 min-w-0">' +
            '      <span class="whitespace-normal leading-snug break-words">' + drawerLabel + '</span>' +
            jargonHint +
            '    </span>' +
            ICONS.chevron +
            '  </button>' +
            '  <div id="' + drawerId + '" class="drawer-panel hidden mt-3 space-y-4">' +
            drawerParts.join("") +
            '  </div>' +
            '</div>'
          );
        }}

        var whyBlock = "";
        if (resolved.why_it_matters) {{
          whyBlock = (
            '<div class="rounded-2xl bg-[var(--content)] border border-[var(--card-border)] p-3.5 sm:p-4 space-y-1">' +
            '  <div class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' + escapeHtml(t("whyItMatters")) + '</div>' +
            '  <p class="text-sm leading-relaxed text-[var(--foreground)] break-words">' + escapeHtml(resolved.why_it_matters) + '</p>' +
            '</div>'
          );
        }}

        var originalTitleHtml = resolved.originalTitle
          ? '<p class="text-xs text-[var(--muted-foreground)] leading-snug mt-1 break-words">' + escapeHtml(resolved.originalTitle) + '</p>'
          : '';

        var articleBtnLabel = (!isRss && articleUrl === hnUrl) ? t("readOnHn") : t("readArticle");
        var hnButtonHtml = "";
        if (hnUrl && articleUrl !== hnUrl) {{
          hnButtonHtml = (
            '<a href="' + escapeHtml(hnUrl) + '" target="_blank" rel="noopener noreferrer"' +
            ' class="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-full bg-[var(--secondary)] text-[var(--secondary-foreground)] border border-[var(--card-border)] text-xs font-semibold hover:opacity-90 transition-opacity whitespace-nowrap">' +
            ICONS.chat + '<span>' + escapeHtml(t("hnDiscussion")) + '</span></a>'
          );
        }}

        var hotCardCls = story.is_hot ? "story-card-hot" : "";
        return (
          '<article class="story-card ' + hotCardCls + ' rounded-3xl bg-[var(--card)] border border-[var(--border)] overflow-hidden transition-all duration-200"' +
          ' data-feed="' + escapeHtml(feedKey) + '"' +
          cardLangAttr +
          ' data-story-id="' + escapeHtml(storyId) + '"' +
          ' data-hot="' + (story.is_hot ? "true" : "false") + '"' +
          ' data-advanced="' + (story.is_advanced ? "true" : "false") + '"' +
          ' data-read="' + (isRead ? "true" : "false") + '">' +
          '  <div class="p-4 sm:p-6 space-y-3.5">' +
          '    <div class="flex flex-wrap items-center justify-between gap-2">' +
          '      <div class="flex items-center gap-2 min-w-0">' +
          '        <span class="inline-flex items-center justify-center px-2 py-0.5 rounded-lg bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold tabular-nums text-[var(--muted-foreground)] shrink-0">' + escapeHtml(rankLabel) + '</span>' +
          '        <span class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)] whitespace-normal leading-snug break-words">' + escapeHtml(category) + '</span>' +
          '      </div>' +
          '      <div class="flex flex-wrap items-center gap-1.5">' +
          renderStoryBadges(story) +
          '      </div>' +
          '    </div>' +
          '    <div>' +
          '      <h2 class="text-lg sm:text-[20px] font-bold leading-snug tracking-tight text-[var(--foreground)] break-words">' +
          '        <a href="' + escapeHtml(articleUrl) + '" target="_blank" rel="noopener noreferrer" class="hover:text-[var(--link)] transition-colors">' +
          escapeHtml(resolved.title) +
          '        </a>' +
          '      </h2>' +
          originalTitleHtml +
          '    </div>' +
          '    <div class="flex flex-wrap items-center gap-x-3.5 gap-y-1.5 text-xs text-[var(--muted-foreground)] tabular-nums">' +
          '      <span class="inline-flex items-center gap-1 min-w-0 max-w-full">' + ICONS.globe + '<span class="break-words">' + escapeHtml(sourceLabel) + '</span></span>' +
          statsHtml +
          '      <span class="inline-flex items-center gap-1">' + ICONS.clock + '<span>' + escapeHtml(t("readTimeMin", {{ m: story.reading_time_min || 2 }})) + '</span></span>' +
          fallbackTagHtml +
          '    </div>' +
          '    <p class="text-sm sm:text-[15px] font-medium leading-relaxed text-[var(--foreground)] break-words">' + escapeHtml(resolved.tldr) + '</p>' +
          whyBlock +
          drawerHtml +
          '  </div>' +
          '  <div class="px-4 sm:px-6 py-3 bg-[var(--content)] border-t border-[var(--card-border)] flex flex-wrap items-center justify-between gap-2">' +
          '    <div class="flex flex-wrap items-center gap-2">' +
          '      <a href="' + escapeHtml(articleUrl) + '" target="_blank" rel="noopener noreferrer"' +
          '         class="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-full bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold hover:opacity-90 transition-opacity whitespace-nowrap">' +
          '        <span>' + escapeHtml(articleBtnLabel) + '</span>' + ICONS.external +
          '      </a>' +
          hnButtonHtml +
          '    </div>' +
          '    <button type="button"' +
          '            class="mark-read-btn inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-full border border-[var(--border)] bg-[var(--card)] text-[var(--foreground)] text-xs font-semibold hover:border-[var(--primary)] transition-colors cursor-pointer whitespace-nowrap"' +
          '            data-story-id="' + escapeHtml(storyId) + '"' +
          '            aria-pressed="' + (isRead ? "true" : "false") + '">' +
          ICONS.check + '<span class="mark-read-label">' + escapeHtml(isRead ? t("markedRead") : t("markRead")) + '</span>' +
          '    </button>' +
          '  </div>' +
          '</article>'
        );
      }}

      function scopeBadgeClass(scope) {{
        var s = String(scope || "").toLowerCase();
        if (s === "ai") return "badge-scope-ai";
        if (s === "ai & tech" || s === "ai and tech") return "badge-scope-aitech";
        if (s === "world") return "badge-scope-world";
        if (s === "japan") return "badge-scope-japan";
        if (s === "overall") return "badge-scope-overall";
        return "badge-scope-both";
      }}

      function scopeBadgeLabel(scope) {{
        var s = String(scope || "").toLowerCase();
        if (s === "ai") return t("scopeAi");
        if (s === "ai & tech" || s === "ai and tech") return t("scopeAiTech");
        if (s === "world") return t("scopeWorld");
        if (s === "japan") return t("scopeJapan");
        if (s === "overall") return t("scopeOverall");
        return String(scope || "");
      }}

      function renderWeeklyHtml() {{
        if (!WEEKLY) return "";
        var isJa = activeLang === "ja";
        var wJa = (isJa && WEEKLY.translations && WEEKLY.translations.ja) ? WEEKLY.translations.ja : null;
        var weeklyRangeLabel = formatWeeklyRange(WEEKLY);
        var daysCovered = Array.isArray(WEEKLY.days_covered) ? WEEKLY.days_covered : [];
        var daysLabel = daysCovered.length > 0
          ? t(daysCovered.length === 1 ? "daysCoveredOne" : "daysCoveredMany", {{ n: daysCovered.length }})
          : "";
        var weeklyHeadline = (wJa && wJa.headline) || WEEKLY.headline || t("feedWeekly");
        var weeklySummary = (wJa && wJa.summary) || WEEKLY.summary || "";
        var sections = [];

        // 1. Hero Weekly Headline & Summary Card
        sections.push(
          '<section class="pulse-card rounded-3xl border p-5 sm:p-6 space-y-3" aria-label="' + escapeHtml(t("feedWeekly")) + '">' +
          '  <div class="flex flex-wrap items-center gap-2 text-xs font-semibold">' +
          (weeklyRangeLabel ? '<span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[var(--card)] border border-[var(--border)] text-[var(--primary)]">' + ICONS.calendar + '<span>' + escapeHtml(weeklyRangeLabel) + '</span></span>' : '') +
          (daysLabel ? '<span class="inline-flex items-center px-2.5 py-1 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-[var(--muted-foreground)] tabular-nums">' + escapeHtml(daysLabel) + '</span>' : '') +
          '  </div>' +
          '  <h2 class="text-xl sm:text-2xl font-bold leading-snug tracking-tight text-[var(--foreground)] break-words">' + escapeHtml(weeklyHeadline) + '</h2>' +
          (weeklySummary ? '<p class="text-sm sm:text-[15px] leading-relaxed text-[var(--foreground)] break-words">' + escapeHtml(weeklySummary) + '</p>' : '') +
          '</section>'
        );

        // 2. The Week's Big Picture
        if (Array.isArray(WEEKLY.big_picture) && WEEKLY.big_picture.length > 0) {{
          var themeCards = WEEKLY.big_picture.map(function (item) {{
            var tr = (isJa && item.translations && item.translations.ja) ? item.translations.ja : null;
            var bpTheme = (tr && tr.theme) || item.theme;
            var bpExp = (tr && tr.explanation) || item.explanation;
            return (
              '<article class="story-card rounded-3xl bg-[var(--card)] border border-[var(--border)] p-4 sm:p-5 space-y-2">' +
              '  <div class="flex flex-wrap items-center justify-between gap-2">' +
              '    <h3 class="text-base sm:text-lg font-bold leading-snug text-[var(--foreground)] break-words">' + escapeHtml(bpTheme) + '</h3>' +
              '    <span class="' + scopeBadgeClass(item.scope) + ' inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold whitespace-nowrap shrink-0">' + escapeHtml(scopeBadgeLabel(item.scope)) + '</span>' +
              '  </div>' +
              '  <p class="text-sm leading-relaxed text-[var(--muted-foreground)] break-words">' + escapeHtml(bpExp) + '</p>' +
              '</article>'
            );
          }}).join("");

          sections.push(
            '<section class="space-y-3" aria-label="' + escapeHtml(t("weeklyBigPicture")) + '">' +
            '  <div class="flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' +
            '    <span class="text-[var(--primary)] inline-flex">' + ICONS.layers + '</span>' +
            '    <span>' + escapeHtml(t("weeklyBigPicture")) + '</span>' +
            '  </div>' +
            '  <div class="space-y-3">' + themeCards + '</div>' +
            '</section>'
          );
        }}

        // 3. What to Carry Forward
        if (Array.isArray(WEEKLY.carry_forward) && WEEKLY.carry_forward.length > 0) {{
          var carryRows = WEEKLY.carry_forward.map(function (item, idx) {{
            var numLabel = idx + 1 < 10 ? ("0" + (idx + 1)) : String(idx + 1);
            var tr = (isJa && item.translations && item.translations.ja) ? item.translations.ja : null;
            var cfPoint = (tr && tr.point) || item.point;
            var cfDetail = (tr && tr.detail) || item.detail;
            return (
              '<li class="p-4 sm:p-5 flex items-start gap-3.5">' +
              '  <span class="inline-flex items-center justify-center w-7 h-7 rounded-xl bg-[var(--content)] border border-[var(--card-border)] text-xs font-bold tabular-nums text-[var(--primary)] shrink-0 mt-0.5">' + numLabel + '</span>' +
              '  <div class="min-w-0 space-y-1">' +
              '    <p class="text-sm sm:text-[15px] font-semibold leading-snug text-[var(--foreground)] break-words">' + escapeHtml(cfPoint) + '</p>' +
              (cfDetail ? '<p class="text-sm leading-relaxed text-[var(--muted-foreground)] break-words">' + escapeHtml(cfDetail) + '</p>' : '') +
              '  </div>' +
              '</li>'
            );
          }}).join("");

          sections.push(
            '<section class="space-y-3" aria-label="' + escapeHtml(t("weeklyCarryForward")) + '">' +
            '  <div class="flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' +
            '    <span class="text-[var(--primary)] inline-flex">' + ICONS.lightbulb + '</span>' +
            '    <span>' + escapeHtml(t("weeklyCarryForward")) + '</span>' +
            '  </div>' +
            '  <ol class="story-card rounded-3xl bg-[var(--card)] border border-[var(--border)] divide-y divide-[var(--card-border)] overflow-hidden">' +
            carryRows +
            '  </ol>' +
            '</section>'
          );
        }}

        // 4. Top Must-Reads of the Week
        if (Array.isArray(WEEKLY.must_reads) && WEEKLY.must_reads.length > 0) {{
          var mustReadCards = WEEKLY.must_reads.map(function (story) {{
            var isRssMR = story.source_type === "rss";
            var hnUrl = safeHttpUrl(story.hn_url, isRssMR ? "" : "https://news.ycombinator.com");
            var articleUrl = safeHttpUrl(story.url, hnUrl || "#");
            var articleLabel = (!isRssMR && articleUrl === hnUrl) ? t("readOnHn") : t("readArticle");
            var dateBadge = formatShortIsoDate(story.date);
            var feedLabelMap = {{ ai: t("feedAi"), world: t("feedWorld"), japan: t("feedJapan"), overall: t("feedOverall") }};
            var feedLabel = feedLabelMap[story.feed] || t("feedAi");
            var mrSource = isRssMR ? (story.source_name || story.domain || "") : (story.domain || "news.ycombinator.com");
            var hotCls = story.is_hot ? "story-card-hot" : "";

            var mrNativeLang = story.lang || (story.feed === "japan" ? "ja" : "en");
            var mrTitle = story.title || "";
            var mrOriginalTitle = null;
            var mrFallbackNative = false;
            if (activeLang !== mrNativeLang) {{
              var trTitle = story.translations && story.translations[activeLang] && story.translations[activeLang].title;
              if (trTitle) {{
                mrTitle = trTitle;
                if (trTitle !== story.title) mrOriginalTitle = story.title;
              }} else {{
                mrFallbackNative = true;
              }}
            }}
            var mrWhyRead = isJa
              ? ((story.translations && story.translations.ja && story.translations.ja.why_read) || story.why_read)
              : story.why_read;
            var mrOrigHtml = mrOriginalTitle
              ? '<p class="text-xs text-[var(--muted-foreground)] leading-snug mt-1 break-words">' + escapeHtml(mrOriginalTitle) + '</p>'
              : '';
            var mrFallbackTag = mrFallbackNative
              ? '<span class="inline-flex items-center px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-medium text-[var(--muted-foreground)] whitespace-nowrap">' + escapeHtml(mrNativeLang === "ja" ? t("fallbackNativeJa") : t("fallbackNativeEn")) + '</span>'
              : '';

            var hnBtn = (hnUrl && articleUrl !== hnUrl)
              ? '<a href="' + escapeHtml(hnUrl) + '" target="_blank" rel="noopener noreferrer" class="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-full bg-[var(--secondary)] text-[var(--secondary-foreground)] border border-[var(--card-border)] text-xs font-semibold hover:opacity-90 transition-opacity whitespace-nowrap">' + ICONS.chat + '<span>' + escapeHtml(t("hnDiscussion")) + '</span></a>'
              : "";

            return (
              '<article class="story-card ' + hotCls + ' rounded-3xl bg-[var(--card)] border border-[var(--border)] overflow-hidden">' +
              '  <div class="p-4 sm:p-5 space-y-3">' +
              '    <div class="flex flex-wrap items-center justify-between gap-2">' +
              '      <div class="flex flex-wrap items-center gap-1.5">' +
              (dateBadge ? '<span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-semibold text-[var(--foreground)] tabular-nums whitespace-nowrap">' + ICONS.calendar + '<span>' + escapeHtml(dateBadge) + '</span></span>' : '') +
              '        <span class="inline-flex items-center px-2.5 py-1 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-medium text-[var(--muted-foreground)] whitespace-nowrap">' + escapeHtml(feedLabel) + '</span>' +
              '      </div>' +
              '      <div class="flex flex-wrap items-center gap-1.5">' +
              renderStoryBadges(story) +
              '      </div>' +
              '    </div>' +
              '    <div>' +
              '      <h3 class="text-base sm:text-lg font-bold leading-snug tracking-tight text-[var(--foreground)] break-words">' +
              '        <a href="' + escapeHtml(articleUrl) + '" target="_blank" rel="noopener noreferrer" class="hover:text-[var(--link)] transition-colors">' + escapeHtml(mrTitle) + '</a>' +
              '      </h3>' +
              mrOrigHtml +
              '    </div>' +
              '    <div class="flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">' +
              '      <span class="inline-flex items-center gap-1 min-w-0 max-w-full">' + ICONS.globe + '<span class="break-words">' + escapeHtml(mrSource) + '</span></span>' +
              mrFallbackTag +
              '    </div>' +
              (mrWhyRead
                ? '<div class="rounded-2xl bg-[var(--content)] border border-[var(--card-border)] p-3.5 space-y-1">' +
                  '  <div class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' + escapeHtml(t("weeklyWhyRead")) + '</div>' +
                  '  <p class="text-sm leading-relaxed text-[var(--foreground)] break-words">' + escapeHtml(mrWhyRead) + '</p>' +
                  '</div>'
                : '') +
              '  </div>' +
              '  <div class="px-4 sm:px-5 py-3 bg-[var(--content)] border-t border-[var(--card-border)] flex flex-wrap items-center gap-2">' +
              '    <a href="' + escapeHtml(articleUrl) + '" target="_blank" rel="noopener noreferrer" class="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-full bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold hover:opacity-90 transition-opacity whitespace-nowrap">' +
              '      <span>' + escapeHtml(articleLabel) + '</span>' + ICONS.external +
              '    </a>' +
              hnBtn +
              '  </div>' +
              '</article>'
            );
          }}).join("");

          sections.push(
            '<section class="space-y-3" aria-label="' + escapeHtml(t("weeklyMustReads")) + '">' +
            '  <div class="flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' +
            '    <span class="text-[var(--primary)] inline-flex">' + ICONS.bookmark + '</span>' +
            '    <span>' + escapeHtml(t("weeklyMustReads")) + '</span>' +
            '  </div>' +
            '  <div class="space-y-3">' + mustReadCards + '</div>' +
            '</section>'
          );
        }}

        // 5. Weekly AI Vocabulary Recap
        if (Array.isArray(WEEKLY.vocabulary_recap) && WEEKLY.vocabulary_recap.length > 0) {{
          var vocabRows = WEEKLY.vocabulary_recap.map(function (entry) {{
            var tr = (isJa && entry.translations && entry.translations.ja) ? entry.translations.ja : null;
            var vTerm = (tr && tr.term) || entry.term;
            var vMeaning = (tr && tr.meaning) || entry.meaning;
            var vSeenIn = (tr && tr.seen_in) || entry.seen_in;
            return (
              '<div class="p-4 sm:p-5 space-y-1.5">' +
              '  <div class="flex flex-wrap items-center justify-between gap-2">' +
              '    <dt class="text-sm sm:text-[15px] font-semibold text-[var(--foreground)] break-words">' + escapeHtml(vTerm) + '</dt>' +
              (vSeenIn
                ? '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-xs font-medium text-[var(--muted-foreground)] whitespace-normal break-words leading-snug">' + escapeHtml(vSeenIn) + '</span>'
                : '') +
              '  </div>' +
              '  <dd class="text-sm leading-relaxed text-[var(--muted-foreground)] break-words">' + escapeHtml(vMeaning) + '</dd>' +
              '</div>'
            );
          }}).join("");

          sections.push(
            '<section class="space-y-3" aria-label="' + escapeHtml(t("weeklyVocabRecap")) + '">' +
            '  <div class="flex items-center gap-2 px-1 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">' +
            '    <span class="text-[var(--primary)] inline-flex">' + ICONS.book + '</span>' +
            '    <span>' + escapeHtml(t("weeklyVocabRecap")) + '</span>' +
            '  </div>' +
            '  <dl class="story-card rounded-3xl bg-[var(--card)] border border-[var(--border)] divide-y divide-[var(--card-border)] overflow-hidden">' +
            vocabRows +
            '  </dl>' +
            '</section>'
          );
        }}

        // 6. Back to Daily Briefing CTA
        sections.push(
          '<div class="pt-2 flex justify-center">' +
          '  <button id="back-to-daily-btn" type="button"' +
          '          class="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-full bg-[var(--card)] border border-[var(--border)] text-xs font-semibold text-[var(--foreground)] hover:border-[var(--primary)] hover:text-[var(--primary)] transition-colors cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--primary)]">' +
          ICONS.arrowLeft + '<span>' + escapeHtml(t("backToDaily")) + '</span>' +
          '  </button>' +
          '</div>'
        );

        return sections.join("");
      }}

      function getCurrentCards() {{
        if (!storyList) return [];
        return Array.prototype.slice.call(storyList.querySelectorAll(".story-card"));
      }}

      function getCurrentDrawerToggles() {{
        if (!storyList) return [];
        return Array.prototype.slice.call(storyList.querySelectorAll(".drawer-toggle"));
      }}

      function setDrawerState(toggleBtn, expanded) {{
        var targetId = toggleBtn.getAttribute("data-drawer-target");
        var panel = targetId ? document.getElementById(targetId) : null;
        toggleBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
        if (panel) {{
          if (expanded) {{
            panel.classList.remove("hidden");
          }} else {{
            panel.classList.add("hidden");
          }}
        }}
      }}

      function syncExpandAllUI() {{
        var toggles = getCurrentDrawerToggles();
        allExpanded =
          toggles.length > 0 &&
          toggles.every(function (btn) {{
            return btn.getAttribute("aria-expanded") === "true";
          }});
        if (expandAllBtn) {{
          expandAllBtn.setAttribute("aria-pressed", allExpanded ? "true" : "false");
        }}
        if (expandAllLabel) {{
          expandAllLabel.textContent = allExpanded ? t("collapseDetails") : t("expandDetails");
        }}
      }}

      function updateProgressUI() {{
        if (activeFeed === "weekly") return;
        var feedObj = getFeedObj(activeDate, activeFeed);
        if (!feedObj) return;
        var readSet = getReadSet(feedObj.storage_key);
        var cards = getCurrentCards();
        var totalStories = feedObj.total_stories;
        var validReadCount = 0;

        cards.forEach(function (card) {{
          var id = card.getAttribute("data-story-id");
          var isRead = readSet.has(id);
          if (isRead) validReadCount += 1;
          card.setAttribute("data-read", isRead ? "true" : "false");
          var btn = card.querySelector(".mark-read-btn");
          if (btn) {{
            btn.setAttribute("aria-pressed", isRead ? "true" : "false");
            var lbl = btn.querySelector(".mark-read-label");
            if (lbl) lbl.textContent = isRead ? t("markedRead") : t("markRead");
          }}
        }});

        if (progressText) {{
          progressText.textContent = t("progressRead", {{ r: validReadCount, t: totalStories }});
        }}
        var pct = totalStories > 0 ? Math.round((validReadCount / totalStories) * 100) : 0;
        if (progressFill) {{
          progressFill.style.width = pct + "%";
        }}
        if (progressWrap) {{
          progressWrap.setAttribute("aria-valuemax", String(totalStories));
          progressWrap.setAttribute("aria-valuenow", String(validReadCount));
        }}
        if (progressDot) {{
          progressDot.style.backgroundColor =
            validReadCount >= totalStories && totalStories > 0
              ? "var(--success)"
              : "var(--primary)";
        }}
        if (clearReadBtn) {{
          if (validReadCount > 0) {{
            clearReadBtn.classList.remove("hidden");
          }} else {{
            clearReadBtn.classList.add("hidden");
          }}
        }}
      }}

      function applyFilters() {{
        if (activeFeed === "weekly") {{
          if (emptyState) emptyState.classList.add("hidden");
          return;
        }}
        var feedObj = getFeedObj(activeDate, activeFeed);
        var cards = getCurrentCards();
        var visibleCount = 0;

        cards.forEach(function (card) {{
          var isHot = card.getAttribute("data-hot") === "true";
          var isAdvanced = card.getAttribute("data-advanced") === "true";
          var isRead = card.getAttribute("data-read") === "true";

          var matchesFilter = true;
          if (activeFilter === "hot") {{
            matchesFilter = isHot;
          }} else if (activeFilter === "beginner") {{
            matchesFilter = !isAdvanced;
          }} else if (activeFilter === "advanced") {{
            matchesFilter = isAdvanced;
          }}

          var visible = matchesFilter && (!hideRead || !isRead);
          if (visible) {{
            card.classList.remove("hidden");
            visibleCount += 1;
          }} else {{
            card.classList.add("hidden");
          }}
        }});

        if (emptyState) {{
          if (visibleCount === 0) {{
            var hasStories = Boolean(feedObj && feedObj.total_stories > 0);
            if (emptyStateTitle) {{
              emptyStateTitle.textContent = hasStories
                ? t("emptyCaughtUpTitle")
                : t("emptyNoArchiveTitle");
            }}
            if (emptyStateDesc) {{
              emptyStateDesc.textContent = hasStories
                ? t("emptyCaughtUpDesc")
                : t("emptyNoArchiveDesc");
            }}
            if (resetFiltersBtn) {{
              if (hasStories) {{
                resetFiltersBtn.classList.remove("hidden");
              }} else {{
                resetFiltersBtn.classList.add("hidden");
              }}
            }}
            emptyState.classList.remove("hidden");
          }} else {{
            emptyState.classList.add("hidden");
          }}
        }}
      }}

      function setFilter(nextFilter) {{
        activeFilter = nextFilter;
        filterButtons.forEach(function (btn) {{
          var isMatch = btn.getAttribute("data-filter") === nextFilter;
          btn.setAttribute("aria-pressed", isMatch ? "true" : "false");
        }});
        applyFilters();
      }}

      function syncFeedMenuSelection() {{
        var day = getCurrentDay();
        if (day && day.feeds) {{
          if (menuCountAi && day.feeds.ai) {{
            menuCountAi.textContent = String(day.feeds.ai.total_stories);
          }}
          if (menuCountWorld && day.feeds.world) {{
            menuCountWorld.textContent = String(day.feeds.world.total_stories);
          }}
          if (menuCountJapan && day.feeds.japan) {{
            menuCountJapan.textContent = String(day.feeds.japan.total_stories);
          }}
        }}
        feedOptions.forEach(function (opt) {{
          var isSelected = opt.getAttribute("data-feed-option") === activeFeed;
          opt.setAttribute("aria-checked", isSelected ? "true" : "false");
        }});
      }}

      function getFeedLabelI18n(feedKey) {{
        if (feedKey === "world") return t("feedWorld");
        if (feedKey === "japan") return t("feedJapan");
        if (feedKey === "weekly") return t("feedWeekly");
        return t("feedAi");
      }}

      function getFeedSubtitleI18n(feedKey) {{
        if (feedKey === "world") return t("subtitleWorld");
        if (feedKey === "japan") return t("subtitleJapan");
        if (feedKey === "weekly") return t("subtitleWeekly");
        return t("subtitleAi");
      }}

      function renderActiveView(options) {{
        var preserveState = Boolean(options && options.preserveState);
        var day = getCurrentDay();
        syncFeedMenuSelection();

        if (activeFeed === "weekly" && WEEKLY) {{
          // Weekly Conclusion view
          var weeklyTitleLabel = t("feedWeekly");
          var weeklyRangeStr = formatWeeklyRange(WEEKLY);
          document.title = weeklyTitleLabel + (weeklyRangeStr ? (" \u00b7 " + weeklyRangeStr) : "");
          if (switcherTitle) switcherTitle.textContent = weeklyTitleLabel;
          if (headerDate) headerDate.textContent = formatHeaderDate(WEEKLY.generated_date || (day ? day.date : activeDate));
          if (headerGreeting) headerGreeting.textContent = t("greetingWeekly", {{ week_id: WEEKLY.week_id || weeklyTitleLabel }});
          if (summaryAdvancedSep) summaryAdvancedSep.classList.remove("hidden");
          if (footerSource) footerSource.textContent = t("footerSourceWeekly");
          if (headerSubtitle) headerSubtitle.textContent = t("subtitleWeekly");

          if (progressPill) progressPill.classList.add("hidden");
          if (weeklyCoveragePill) weeklyCoveragePill.classList.remove("hidden");
          if (weeklyCoverageText) weeklyCoverageText.textContent = weeklyRangeStr || weeklyTitleLabel;
          if (dailySummaryStrip) dailySummaryStrip.classList.add("hidden");
          if (weeklyBanner) weeklyBanner.classList.add("hidden");
          if (pulseCard) pulseCard.classList.add("hidden");
          if (filterBar) filterBar.classList.add("hidden");
          if (storyList) storyList.classList.add("hidden");
          if (emptyState) emptyState.classList.add("hidden");
          if (clearReadBtn) clearReadBtn.classList.add("hidden");

          var savedWeeklyScroll = preserveState ? window.scrollY : null;
          if (weeklyPanel) {{
            weeklyPanel.innerHTML = renderWeeklyHtml();
            weeklyPanel.classList.remove("hidden");
          }}
          if (footerMeta) {{
            footerMeta.textContent = weeklyRangeStr ? (weeklyRangeStr + " \u00b7 ") : "";
          }}
          if (preserveState && savedWeeklyScroll !== null) {{
            window.scrollTo(0, savedWeeklyScroll);
          }}
          return;
        }}

        // Daily view (AI, World or Japan)
        if (!day) return;
        var feedObj = getFeedObj(activeDate, activeFeed) || getFeedObj(activeDate, "ai");
        if (!feedObj) return;

        var savedScrollY = preserveState ? window.scrollY : null;
        var expandedStoryIds = Object.create(null);
        if (preserveState && storyList) {{
          var openToggles = storyList.querySelectorAll('.drawer-toggle[aria-expanded="true"]');
          for (var oi = 0; oi < openToggles.length; oi += 1) {{
            var art = openToggles[oi].closest("article[data-story-id]");
            if (art) expandedStoryIds[art.getAttribute("data-story-id")] = true;
          }}
        }}

        var feedTitleLabel = getFeedLabelI18n(feedObj.key);
        var displayHeaderDate = formatHeaderDate(day.date);

        document.title = feedTitleLabel + " \u00b7 " + displayHeaderDate;
        if (switcherTitle) switcherTitle.textContent = feedTitleLabel;
        if (headerDate) headerDate.textContent = displayHeaderDate;
        if (headerGreeting) headerGreeting.textContent = t("greetingDaily");
        if (headerSubtitle) headerSubtitle.textContent = getFeedSubtitleI18n(feedObj.key);

        if (progressPill) progressPill.classList.remove("hidden");
        if (weeklyCoveragePill) weeklyCoveragePill.classList.add("hidden");
        if (dailySummaryStrip) dailySummaryStrip.classList.remove("hidden");
        if (filterBar) filterBar.classList.remove("hidden");
        if (storyList) storyList.classList.remove("hidden");
        if (weeklyPanel) weeklyPanel.classList.add("hidden");

        // Show Weekly Conclusion banner on newest date when available and not dismissed
        if (weeklyBanner) {{
          if (WEEKLY && day.is_latest && !weeklyBannerDismissed) {{
            if (weeklyBannerText) weeklyBannerText.textContent = t("weeklyBannerReady", {{ range: formatWeeklyRange(WEEKLY) }});
            weeklyBanner.classList.remove("hidden");
          }} else {{
            weeklyBanner.classList.add("hidden");
          }}
        }}

        // Update summary strip
        if (summaryStories) summaryStories.textContent = t(feedObj.total_stories === 1 ? "summaryStoryOne" : "summaryStoryMany", {{ n: feedObj.total_stories }});
        if (summaryReadTime) summaryReadTime.textContent = t("readTimeMin", {{ m: feedObj.total_read_min }});
        if (summaryHot) summaryHot.textContent = t("summaryHot", {{ n: feedObj.hot_count }});
        if (summaryAdvanced) summaryAdvanced.textContent = t("summaryAdvanced", {{ n: feedObj.advanced_count }});
        var feedIsRss = feedObj.source_type === "rss";
        if (summaryAdvanced) summaryAdvanced.classList.toggle("hidden", feedIsRss);
        if (summaryAdvancedSep) summaryAdvancedSep.classList.toggle("hidden", feedIsRss);
        filterButtons.forEach(function (btn) {{
          var f = btn.getAttribute("data-filter");
          if (f === "beginner" || f === "advanced") btn.classList.toggle("hidden", feedIsRss);
        }});
        if (footerSource) {{
          var footerMap = {{
            ai: t("footerSourceAi"),
            world: t("footerSourceWorld"),
            japan: t("footerSourceJapan")
          }};
          footerSource.textContent = footerMap[feedObj.key] || t("footerSourceAi");
        }}

        // Update Today's Pulse card
        if (pulseCard && pulseText) {{
          if (pulseHeading) {{
            pulseHeading.textContent = day.is_latest
              ? t("pulseToday")
              : t("pulseDaily", {{ date: formatShortIsoDate(day.date) }});
          }}
          var feedNativeLang = feedObj.lang || "en";
          var pulseSummary = feedObj.hot_theme_summary || "";
          if (activeLang !== feedNativeLang && feedObj.translations && feedObj.translations[activeLang] && feedObj.translations[activeLang].hot_theme_summary) {{
            pulseSummary = feedObj.translations[activeLang].hot_theme_summary;
          }}
          if (pulseSummary) {{
            pulseText.textContent = pulseSummary;
            pulseCard.classList.remove("hidden");
          }} else {{
            pulseText.textContent = "";
            pulseCard.classList.add("hidden");
          }}
        }}

        // Update segmented filter counts
        if (filterCountAll) filterCountAll.textContent = String(feedObj.total_stories);
        if (filterCountHot) filterCountHot.textContent = String(feedObj.hot_count);
        if (filterCountBeginner) filterCountBeginner.textContent = String(feedObj.beginner_count);
        if (filterCountAdvanced) filterCountAdvanced.textContent = String(feedObj.advanced_count);

        // Update footer metadata
        if (footerMeta) {{
          footerMeta.textContent = formatGeneratedMeta(feedObj.generated_at) || feedObj.footer_meta || "";
        }}

        // Render story cards cleanly from sanitized JSON
        var readSet = getReadSet(feedObj.storage_key);
        if (storyList) {{
          var cardsHtml = (feedObj.stories || []).map(function (story, idx) {{
            var isRead = readSet.has(String(story.id));
            return renderStoryCardHtml(story, idx, feedObj.key, day.date, isRead, feedObj.lang || "en");
          }}).join("");
          storyList.innerHTML = cardsHtml;
        }}

        if (preserveState) {{
          if (storyList) {{
            var newToggles = storyList.querySelectorAll(".drawer-toggle");
            for (var ni = 0; ni < newToggles.length; ni += 1) {{
              var newArt = newToggles[ni].closest("article[data-story-id]");
              if (newArt && expandedStoryIds[newArt.getAttribute("data-story-id")]) {{
                setDrawerState(newToggles[ni], true);
              }}
            }}
          }}
          syncExpandAllUI();
          updateProgressUI();
          applyFilters();
          if (savedScrollY !== null) {{
            window.scrollTo(0, savedScrollY);
          }}
        }} else {{
          // Reset transient view toggles cleanly on date/feed switch
          hideRead = false;
          if (hideReadBtn) hideReadBtn.setAttribute("aria-pressed", "false");
          allExpanded = false;
          syncExpandAllUI();
          updateProgressUI();
          setFilter("all");
        }}
      }}

      function setLanguage(nextLang) {{
        var target = nextLang === "ja" ? "ja" : "en";
        activeLang = target;
        try {{ window.localStorage.setItem(LANG_KEY, target); }} catch (_) {{}}
        document.documentElement.lang = target;
        applyStaticI18n();
        renderDateMenu();
        renderActiveView({{ preserveState: true }});
        updateStorageStatusUI();
        if (typeof refreshThemeUI === "function") refreshThemeUI();
        if (typeof refreshGistUI === "function") refreshGistUI();
      }}

      function switchFeed(nextFeed) {{
        if (nextFeed === "weekly") {{
          if (!WEEKLY) return;
          activeFeed = "weekly";
          activeFilter = "all";
        }} else if (nextFeed === "ai" || nextFeed === "world" || nextFeed === "japan") {{
          activeFeed = nextFeed;
          lastDailyFeed = nextFeed;
        }} else {{
          return;
        }}
        renderActiveView();
      }}

      function switchDate(nextDate) {{
        if (!dayMap[nextDate]) return;
        activeDate = nextDate;
        if (activeFeed === "weekly") {{
          activeFeed = lastDailyFeed;
        }}
        renderActiveView();
      }}

      // Wire interactive iOS Date Switcher button & menu
      if (dateBtn && dateMenu) {{
        dateBtn.addEventListener("click", function (event) {{
          event.stopPropagation();
          setDateMenuOpen(!isDateMenuOpen());
        }});

        dateBtn.addEventListener("keydown", function (event) {{
          if (event.key === "ArrowDown") {{
            event.preventDefault();
            setDateMenuOpen(true);
            var firstOpt = dateMenu.querySelector(".date-option");
            if (firstOpt) firstOpt.focus();
          }}
        }});

        dateMenu.addEventListener("click", function (event) {{
          var opt = event.target.closest(".date-option");
          if (!opt) return;
          var chosenDate = opt.getAttribute("data-date-option");
          if (chosenDate) {{
            switchDate(chosenDate);
          }}
          setDateMenuOpen(false);
          dateBtn.focus();
        }});

        dateMenu.addEventListener("keydown", function (event) {{
          var opts = Array.prototype.slice.call(dateMenu.querySelectorAll(".date-option"));
          if (opts.length === 0) return;
          var idx = opts.indexOf(document.activeElement);
          if (event.key === "ArrowDown") {{
            event.preventDefault();
            opts[(idx + 1 + opts.length) % opts.length].focus();
          }} else if (event.key === "ArrowUp") {{
            event.preventDefault();
            opts[(idx - 1 + opts.length) % opts.length].focus();
          }} else if (event.key === "Home") {{
            event.preventDefault();
            opts[0].focus();
          }} else if (event.key === "End") {{
            event.preventDefault();
            opts[opts.length - 1].focus();
          }} else if (event.key === "Escape") {{
            event.preventDefault();
            setDateMenuOpen(false);
            dateBtn.focus();
          }}
        }});
      }}

      // Wire interactive iOS Feed Switcher button & popover menu
      if (switcherBtn && switcherMenu) {{
        switcherBtn.addEventListener("click", function (event) {{
          event.stopPropagation();
          setFeedMenuOpen(!isFeedMenuOpen());
        }});

        switcherBtn.addEventListener("keydown", function (event) {{
          if (event.key === "ArrowDown") {{
            event.preventDefault();
            setFeedMenuOpen(true);
            if (feedOptions[0]) feedOptions[0].focus();
          }}
        }});

        feedOptions.forEach(function (opt, idx) {{
          opt.addEventListener("click", function () {{
            var chosen = opt.getAttribute("data-feed-option");
            if (chosen && chosen !== activeFeed) {{
              switchFeed(chosen);
            }}
            setFeedMenuOpen(false);
            switcherBtn.focus();
          }});

          opt.addEventListener("keydown", function (event) {{
            if (event.key === "ArrowDown") {{
              event.preventDefault();
              var next = feedOptions[(idx + 1) % feedOptions.length];
              if (next) next.focus();
            }} else if (event.key === "ArrowUp") {{
              event.preventDefault();
              var prev = feedOptions[(idx - 1 + feedOptions.length) % feedOptions.length];
              if (prev) prev.focus();
            }} else if (event.key === "Home") {{
              event.preventDefault();
              if (feedOptions[0]) feedOptions[0].focus();
            }} else if (event.key === "End") {{
              event.preventDefault();
              if (feedOptions[feedOptions.length - 1]) feedOptions[feedOptions.length - 1].focus();
            }} else if (event.key === "Escape") {{
              event.preventDefault();
              setFeedMenuOpen(false);
              switcherBtn.focus();
            }}
          }});
        }});
      }}

      // Global outside-click & Escape dismissal for both menus
      document.addEventListener("click", function (event) {{
        if (isFeedMenuOpen() && switcherWrap && !switcherWrap.contains(event.target)) {{
          setFeedMenuOpen(false);
        }}
        if (isDateMenuOpen() && dateWrap && !dateWrap.contains(event.target)) {{
          setDateMenuOpen(false);
        }}
      }});

      document.addEventListener("keydown", function (event) {{
        if (event.key === "Escape") {{
          if (isFeedMenuOpen()) {{
            event.preventDefault();
            setFeedMenuOpen(false);
            if (switcherBtn) switcherBtn.focus();
          }} else if (isDateMenuOpen()) {{
            event.preventDefault();
            setDateMenuOpen(false);
            if (dateBtn) dateBtn.focus();
          }}
        }}
      }});

      // Wire Weekly Conclusion banner quick-jump & dismiss
      if (weeklyBannerBtn) {{
        weeklyBannerBtn.addEventListener("click", function () {{
          switchFeed("weekly");
          window.scrollTo({{ top: 0, behavior: "smooth" }});
        }});
      }}

      if (weeklyBannerDismiss) {{
        weeklyBannerDismiss.addEventListener("click", function (event) {{
          event.stopPropagation();
          weeklyBannerDismissed = true;
          if (weeklyBanner) weeklyBanner.classList.add("hidden");
        }});
      }}

      // Delegated click handler on Weekly Panel ("Back to Daily Briefing")
      if (weeklyPanel) {{
        weeklyPanel.addEventListener("click", function (event) {{
          var backBtn = event.target.closest("#back-to-daily-btn");
          if (backBtn) {{
            switchFeed(lastDailyFeed);
            window.scrollTo({{ top: 0, behavior: "smooth" }});
          }}
        }});
      }}

      // Delegated click handler on Story List (Drawers + Mark Read)
      if (storyList) {{
        storyList.addEventListener("click", function (event) {{
          var drawerBtn = event.target.closest(".drawer-toggle");
          if (drawerBtn) {{
            var isOpen = drawerBtn.getAttribute("aria-expanded") === "true";
            setDrawerState(drawerBtn, !isOpen);
            syncExpandAllUI();
            return;
          }}

          var readBtn = event.target.closest(".mark-read-btn");
          if (readBtn) {{
            var feedObj = getFeedObj(activeDate, activeFeed);
            var storyId = readBtn.getAttribute("data-story-id");
            if (!feedObj || !storyId) return;
            var readSet = getReadSet(feedObj.storage_key);
            if (readSet.has(storyId)) {{
              readSet.delete(storyId);
            }} else {{
              readSet.add(storyId);
            }}
            saveReadSet(feedObj.storage_key);
            {gist_hook_toggle}
            updateProgressUI();
            applyFilters();
          }}
        }});
      }}

      // Wire segmented filter buttons
      filterButtons.forEach(function (btn) {{
        btn.addEventListener("click", function () {{
          setFilter(btn.getAttribute("data-filter") || "all");
        }});
      }});

      // Wire Hide Read toggle
      if (hideReadBtn) {{
        hideReadBtn.addEventListener("click", function () {{
          hideRead = !hideRead;
          hideReadBtn.setAttribute("aria-pressed", hideRead ? "true" : "false");
          applyFilters();
        }});
      }}

      // Wire Expand / Collapse All toggle
      if (expandAllBtn) {{
        expandAllBtn.addEventListener("click", function () {{
          allExpanded = !allExpanded;
          expandAllBtn.setAttribute("aria-pressed", allExpanded ? "true" : "false");
          if (expandAllLabel) {{
            expandAllLabel.textContent = allExpanded ? t("collapseDetails") : t("expandDetails");
          }}
          getCurrentDrawerToggles().forEach(function (btn) {{
            setDrawerState(btn, allExpanded);
          }});
        }});
      }}

      // Wire Reset Filters button
      if (resetFiltersBtn) {{
        resetFiltersBtn.addEventListener("click", function () {{
          hideRead = false;
          if (hideReadBtn) hideReadBtn.setAttribute("aria-pressed", "false");
          setFilter("all");
        }});
      }}

      // Wire Clear Read Progress button (clears active date + active feed only)
      if (clearReadBtn) {{
        clearReadBtn.addEventListener("click", function () {{
          var feedObj = getFeedObj(activeDate, activeFeed);
          if (!feedObj) return;
          getReadSet(feedObj.storage_key).clear();
          saveReadSet(feedObj.storage_key);
          {gist_hook_clear}
          updateProgressUI();
          applyFilters();
        }});
      }}

      // Wire Copy Read Progress sync button
      if (copyReadSyncBtn) {{
        copyReadSyncBtn.addEventListener("click", function () {{
          var payloadText = buildReadSyncPayload();
          if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {{
            navigator.clipboard.writeText(payloadText).then(
              function () {{
                showCopyFeedback(true);
              }},
              function () {{
                showCopyFeedback(fallbackCopyText(payloadText));
              }}
            );
          }} else {{
            showCopyFeedback(fallbackCopyText(payloadText));
          }}
        }});
      }}

      // Wire Language Toggle button (EN / 日本語)
      if (langToggleBtn) {{
        langToggleBtn.addEventListener("click", function () {{
          setLanguage(activeLang === "ja" ? "en" : "ja");
        }});
      }}

      // Initial render (exact order: storage status -> static i18n -> standalone theme & Gist -> active view)
      updateStorageStatusUI();
      applyStaticI18n();{standalone_theme_js}
      renderActiveView();
    }})();
  </script>
</body>
</html>
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render 7-day archived AI/World/Japan digests and Weekly Conclusion into a standalone iOS-style HTML briefing."
    )
    parser.add_argument(
        "--archive-dir",
        default="data/archive",
        help="Directory containing dated YYYY-MM-DD archive folders (default: data/archive)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="Maximum number of most recent archived days to include (default: 7)",
    )
    parser.add_argument(
        "--weekly-dir",
        default="data/weekly",
        help="Directory containing Weekly Conclusion JSON files (default: data/weekly)",
    )
    parser.add_argument(
        "--input",
        default="data/curated_digest.json",
        help="Fallback path to curated AI digest JSON file if archive-dir is empty (default: data/curated_digest.json)",
    )
    parser.add_argument(
        "--world-input",
        default="data/curated_world_digest.json",
        help="Fallback path to optional curated World digest JSON file (default: data/curated_world_digest.json)",
    )
    parser.add_argument(
        "--japan-input",
        default="data/curated_japan_digest.json",
        help="Fallback path to optional curated Japan digest JSON file (default: data/curated_japan_digest.json)",
    )
    parser.add_argument(
        "--read-state",
        default="data/read_state.json",
        help="Optional path to persisted read-state JSON file (default: data/read_state.json)",
    )
    parser.add_argument(
        "--merge-read-state",
        default=None,
        help="Optional JSON string or file path with copied read progress to merge into --read-state before rendering",
    )
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="Render standalone browser & iOS PWA build (e.g. docs/index.html for GitHub Pages) instead of Antigravity side-pane build",
    )
    parser.add_argument(
        "--output",
        default="digests/ios_briefing.html",
        help="Path to output HTML file (default: digests/ios_briefing.html)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    archive_dir = Path(args.archive_dir) if args.archive_dir else None
    weekly_dir = Path(args.weekly_dir) if args.weekly_dir else None
    read_state_path = Path(args.read_state) if args.read_state else None
    input_path = Path(args.input)
    world_path = Path(args.world_input) if args.world_input else None
    japan_path = Path(args.japan_input) if args.japan_input else None
    output_path = Path(args.output)

    days: list[dict[str, Any]] = []
    if archive_dir is not None:
        try:
            days = load_archive_days(archive_dir, max_days=args.days)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"Error: Failed to parse archive JSON under {archive_dir}: {exc}", file=sys.stderr)
            return 1

    if not days:
        if not input_path.exists():
            print(f"Error: No archive days found in {archive_dir} and fallback input not found: {input_path}", file=sys.stderr)
            return 1
        try:
            digest = load_json_dict(input_path)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"Error: Failed to parse JSON in {input_path}: {exc}", file=sys.stderr)
            return 1

        optional_digests: dict[str, dict[str, Any] | None] = {"World": None, "Japan": None}
        for label, opt_path in (("World", world_path), ("Japan", japan_path)):
            if opt_path is None:
                continue
            if opt_path.exists():
                try:
                    optional_digests[label] = load_json_dict(opt_path)
                except (json.JSONDecodeError, ValueError) as exc:
                    print(f"Error: Failed to parse JSON in {opt_path}: {exc}", file=sys.stderr)
                    return 1
            else:
                print(
                    f"Note: {label} digest not found at {opt_path}; rendering with graceful fallback.",
                    file=sys.stderr,
                )
        world_digest = optional_digests["World"]
        japan_digest = optional_digests["Japan"]

        fallback_date = str((digest or {}).get("date") or "today")
        days = [
            sanitize_day_entry(
                date_slug=fallback_date,
                ai_digest=digest,
                world_digest=world_digest,
                japan_digest=japan_digest,
                is_latest=True,
            )
        ]

    weekly_data: dict[str, Any] | None = None
    if weekly_dir is not None:
        try:
            weekly_data = load_latest_weekly(weekly_dir)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"Error: Failed to parse weekly JSON under {weekly_dir}: {exc}", file=sys.stderr)
            return 1

    persisted_read: dict[str, list[str]] = {}
    if args.merge_read_state:
        target_read_state = read_state_path or Path("data/read_state.json")
        try:
            persisted_read = merge_read_state_file(target_read_state, args.merge_read_state)
        except (json.JSONDecodeError, ValueError, OSError) as exc:
            print(f"Error: Failed to merge read state into {target_read_state}: {exc}", file=sys.stderr)
            return 1
    elif read_state_path is not None:
        try:
            persisted_read = load_read_state(read_state_path)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"Error: Failed to parse read state JSON in {read_state_path}: {exc}", file=sys.stderr)
            return 1

    rendered_html = build_html(
        days=days,
        weekly=weekly_data,
        persisted_read=persisted_read,
        standalone=bool(args.standalone),
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered_html, encoding="utf-8")

    total_ai = sum(d["feeds"]["ai"]["total_stories"] for d in days)
    total_world = sum(d["feeds"]["world"]["total_stories"] for d in days)
    total_japan = sum(d["feeds"]["japan"]["total_stories"] for d in days)
    weekly_note = f" + Weekly ({weekly_data['week_id']})" if weekly_data else ""
    print(
        f"Rendered {len(days)} day(s) ({total_ai} AI + {total_world} World + {total_japan} Japan stories){weekly_note} to {output_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
