"use client";

import { useState, useEffect } from "react";
import { getGroupMembers, GroupMember } from "@/lib/api";
import { Users, User } from "lucide-react";

interface ShareSelectorProps {
  scope: string;
  sharedWith: string[];
  onScopeChange: (scope: string) => void;
  onSharedWithChange: (sharedWith: string[]) => void;
}

export function ShareSelector({
  scope,
  sharedWith,
  onScopeChange,
  onSharedWithChange,
}: ShareSelectorProps) {
  const [members, setMembers] = useState<GroupMember[]>([]);
  const [loadingMembers, setLoadingMembers] = useState(false);

  useEffect(() => {
    // 只在切换到共享模式时加载组成员
    if (scope === "shared") {
      setLoadingMembers(true);
      getGroupMembers()
        .then(setMembers)
        .catch(() => setMembers([]))
        .finally(() => setLoadingMembers(false));
    }
  }, [scope]);

  const isGroupShared = scope === "shared" && sharedWith.length === 0;

  const handleToggleGroup = () => {
    if (isGroupShared) {
      // 当前是组内共享，取消后清空
      return; // 保持组内共享，需要至少选一个
    }
    // 切换到组内共享：清空指定用户列表
    onSharedWithChange([]);
  };

  const handleToggleMember = (memberId: string) => {
    if (sharedWith.includes(memberId)) {
      onSharedWithChange(sharedWith.filter((id) => id !== memberId));
    } else {
      onSharedWithChange([...sharedWith, memberId]);
    }
  };

  return (
    <div>
      <label className="block text-sm font-medium text-foreground mb-1.5">
        可见范围
      </label>
      {/* 主切换：个人 / 共享 */}
      <div className="flex gap-2 mb-2">
        {[
          { value: "personal", label: "个人" },
          { value: "shared", label: "共享" },
        ].map((s) => (
          <button
            key={s.value}
            type="button"
            onClick={() => onScopeChange(s.value)}
            className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium border transition-all duration-200 ${
              scope === s.value
                ? "bg-blue-100 text-blue-600 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800/30"
                : "bg-background text-muted-foreground border-border hover:border-primary/40"
            }`}
          >
            {s.label}
          </button>
        ))}
      </div>

      {/* 共享选项列表 */}
      {scope === "shared" && (
        <div className="mt-2 p-3 rounded-lg border border-border bg-muted/30 space-y-1.5 animate-fade-in-up">
          <p className="text-[11px] font-medium text-muted-foreground mb-1.5">
            选择共享对象（可多选）
          </p>

          {/* 组内共享 */}
          <label
            className={`flex items-center gap-3 px-3 py-2 rounded-lg cursor-pointer transition-all duration-150 ${
              isGroupShared
                ? "bg-blue-100/60 dark:bg-blue-900/25 border border-blue-200/60 dark:border-blue-800/30"
                : "hover:bg-muted/50 border border-transparent"
            }`}
          >
            <input
              type="checkbox"
              checked={isGroupShared}
              onChange={handleToggleGroup}
              className="h-4 w-4 rounded border-muted-foreground/30 text-primary focus:ring-primary/20"
            />
            <Users className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm font-medium text-foreground">
              组内共享
            </span>
            <span className="text-[10px] text-muted-foreground ml-auto">
              所有成员可见
            </span>
          </label>

          {/* 分隔线 */}
          <div className="flex items-center gap-2 py-1">
            <div className="flex-1 h-px bg-border" />
            <span className="text-[10px] text-muted-foreground/50">
              或指定成员
            </span>
            <div className="flex-1 h-px bg-border" />
          </div>

          {/* 组成员列表 */}
          {loadingMembers ? (
            <div className="space-y-1.5 py-1">
              {[1, 2].map((i) => (
                <div
                  key={i}
                  className="h-9 rounded-lg shimmer bg-muted/30"
                />
              ))}
            </div>
          ) : members.length === 0 ? (
            <p className="text-xs text-muted-foreground/60 text-center py-2">
              暂无其他组成员
            </p>
          ) : (
            members.map((member) => (
              <label
                key={member.id}
                className={`flex items-center gap-3 px-3 py-2 rounded-lg cursor-pointer transition-all duration-150 ${
                  sharedWith.includes(String(member.id))
                    ? "bg-emerald-100/60 dark:bg-emerald-900/25 border border-emerald-200/60 dark:border-emerald-800/30"
                    : "hover:bg-muted/50 border border-transparent"
                }`}
              >
                <input
                  type="checkbox"
                  checked={sharedWith.includes(String(member.id))}
                  onChange={() => handleToggleMember(String(member.id))}
                  className="h-4 w-4 rounded border-muted-foreground/30 text-emerald-500 focus:ring-emerald-500/20"
                />
                <User className="h-4 w-4 text-muted-foreground" />
                <span className="text-sm text-foreground">
                  {member.nickname}
                </span>
              </label>
            ))
          )}

          {/* 提示信息 */}
          {!isGroupShared && sharedWith.length === 0 && members.length > 0 && (
            <p className="text-[10px] text-amber-600 dark:text-amber-400 pt-1 text-center">
              请至少选择一个共享对象，或选择"组内共享"
            </p>
          )}
          {sharedWith.length > 0 && (
            <p className="text-[10px] text-muted-foreground/60 pt-1 text-center">
              已选择 {sharedWith.length} 位成员
            </p>
          )}
        </div>
      )}
    </div>
  );
}
