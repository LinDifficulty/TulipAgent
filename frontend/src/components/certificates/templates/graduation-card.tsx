"use client";

import { GraduationCap, Building2, BookOpen, Calendar } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function GraduationCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-emerald-50 to-teal-50 dark:from-emerald-950/30 dark:to-teal-950/20">
      <div className="h-2 bg-gradient-to-r from-emerald-500 to-teal-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-emerald-100 dark:bg-emerald-900/40">
            <GraduationCap className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">{'毕业证'}</span>
        </div>
        <div className="space-y-2.5">
          {data.school && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'毕业院校'}</span>
              <span className="text-foreground font-medium text-xs">{data.school}</span>
            </div>
          )}
          {data.major && (
            <div className="flex items-center gap-2 text-sm">
              <BookOpen className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'专业'}</span>
              <span className="text-foreground font-medium text-xs">{data.major}</span>
            </div>
          )}
          {data.education_level && (
            <div className="flex items-center gap-2 text-sm">
              <GraduationCap className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学历层次'}</span>
              <span className="text-foreground font-medium text-xs">{data.education_level}</span>
            </div>
          )}
          {data.graduation_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'毕业时间'}</span>
              <span className="text-foreground font-medium text-xs">{data.graduation_date}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
