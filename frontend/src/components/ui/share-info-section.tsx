"use client";

import { useState, useEffect } from "react";
import { getGroupMembers, GroupMember } from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { Users, User, Lock, Clock } from "lucide-react";

// Module-level cache to avoid repeated API calls
let cachedMembers: GroupMember[] | null = null;
let cachePromise: Promise<GroupMember[]> | null = null;

function fetchMembers(): Promise<GroupMember[]> {
  if (cachedMembers) return Promise.resolve(cachedMembers);
  if (cachePromise) return cachePromise;
  cachePromise = getGroupMembers()
    .then((members) => {
      cachedMembers = members;
      return members;
    })
    .catch(() => {
      cachePromise = null;
      return [];
    });
  return cachePromise;
}

interface ShareInfoSectionProps {
  scope?: string;
  sharedWith?: string[];
  createdBy?: string;
  createdAt?: string;
  updatedAt?: string;
}

export function ShareInfoSection({
  scope,
  sharedWith,
  createdBy,
  createdAt,
  updatedAt,
}: ShareInfoSectionProps) {
  const { account } = useAuth();
  const [members, setMembers] = useState<GroupMember[]>([]);

  useEffect(() => {
    fetchMembers().then(setMembers);
  }, []);

  const resolveName = (id: string): string => {
    if (String(account?.id) === id) return account?.nickname || "我";
    const member = members.find((m) => String(m.id) === id);
    return member?.nickname || `用户${id}`;
  };

  const isPersonal = scope === "personal";
  const isGroupShared = scope === "shared" && (!sharedWith || sharedWith.length === 0);
  const isSpecificShared = scope === "shared" && sharedWith && sharedWith.length > 0;

  const formatTimestamp = (ts?: string) => {
    if (!ts) return null;
    try {
      const d = new Date(ts);
      if (isNaN(d.getTime())) return ts;
      return d.toLocaleDateString("zh-CN", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return ts;
    }
  };

  const createdAtStr = formatTimestamp(createdAt);
  const updatedAtStr = formatTimestamp(updatedAt);

  return (
    <div className="p-4 rounded-xl border border-border/50 bg-muted/30 space-y-2.5">
      <h4 className="text-xs font-semibold text-muted-foreground/70 uppercase tracking-wide">
        共享信息
      </h4>

      {/* 可见范围 */}
      <div className="flex items-center gap-2.5">
        {isPersonal ? (
          <Lock className="h-4 w-4 text-slate-500 shrink-0" />
        ) : isGroupShared ? (
          <Users className="h-4 w-4 text-blue-500 shrink-0" />
        ) : (
          <User className="h-4 w-4 text-emerald-500 shrink-0" />
        )}
        <div className="flex-1 min-w-0">
          <span className="text-xs text-muted-foreground">可见范围：</span>
          {isPersonal ? (
            <span className="inline-flex items-center text-xs font-medium px-1.5 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600">
              仅自己可见
            </span>
          ) : isGroupShared ? (
            <span className="inline-flex items-center text-xs font-medium px-1.5 py-0.5 rounded-full bg-blue-100 text-blue-600 border border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700">
              组内所有成员可见
            </span>
          ) : (
            <span className="inline-flex items-center text-xs font-medium px-1.5 py-0.5 rounded-full bg-emerald-100 text-emerald-600 border border-emerald-300 dark:bg-emerald-900/30 dark:text-emerald-400 dark:border-emerald-700">
              指定成员可见
            </span>
          )}
        </div>
      </div>

      {/* 指定成员列表 */}
      {isSpecificShared && sharedWith && (
        <div className="flex items-start gap-2.5 pl-0.5">
          <User className="h-4 w-4 text-muted-foreground/30 shrink-0 mt-0.5" />
          <div className="flex-1 min-w-0">
            <span className="text-xs text-muted-foreground">共享给：</span>
            <div className="flex flex-wrap gap-1 mt-1">
              {sharedWith.map((id) => (
                <span
                  key={id}
                  className="inline-flex items-center text-[11px] font-medium px-1.5 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-300 dark:border-emerald-800/30"
                >
                  {resolveName(id)}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* 创建者 */}
      {createdBy && (
        <div className="flex items-center gap-2.5">
          <User className="h-4 w-4 text-muted-foreground/30 shrink-0" />
          <span className="text-xs text-muted-foreground">
            创建者：<span className="text-foreground font-medium">{resolveName(createdBy)}</span>
          </span>
        </div>
      )}

      {/* 时间信息 */}
      {(createdAtStr || updatedAtStr) && (
        <div className="flex items-start gap-2.5">
          <Clock className="h-4 w-4 text-muted-foreground/30 shrink-0 mt-0.5" />
          <div className="flex-1 min-w-0 space-y-0.5">
            {createdAtStr && (
              <p className="text-xs text-muted-foreground">
                创建时间：<span className="text-foreground/80">{createdAtStr}</span>
              </p>
            )}
            {updatedAtStr && updatedAtStr !== createdAtStr && (
              <p className="text-xs text-muted-foreground">
                更新时间：<span className="text-foreground/80">{updatedAtStr}</span>
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
