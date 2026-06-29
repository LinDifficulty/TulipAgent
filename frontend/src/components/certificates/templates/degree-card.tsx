"use client";

import { Award, Building2, BookOpen, Calendar } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function DegreeCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-purple-50 to-violet-50 dark:from-purple-950/30 dark:to-violet-950/20">
      <div className="h-2 bg-gradient-to-r from-purple-500 to-violet-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-purple-100 dark:bg-purple-900/40">
            <Award className="h-4.5 w-4.5 text-purple-600 dark:text-purple-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">{'学位证'}</span>
        </div>
        <div className="space-y-2.5">
          {data.awarding_body && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'授予单位'}</span>
              <span className="text-foreground font-medium text-xs">{data.awarding_body}</span>
            </div>
          )}
          {data.degree_type && (
            <div className="flex items-center gap-2 text-sm">
              <Award className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学位类别'}</span>
              <span className="text-foreground font-medium text-xs">{data.degree_type}</span>
            </div>
          )}
          {data.discipline && (
            <div className="flex items-center gap-2 text-sm">
              <BookOpen className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学科门类'}</span>
              <span className="text-foreground font-medium text-xs">{data.discipline}</span>
            </div>
          )}
          {data.award_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'授予时间'}</span>
              <span className="text-foreground font-medium text-xs">{data.award_date}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
