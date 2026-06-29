"use client";

import { GraduationCap, Building2, BookOpen, Calendar, Award } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function EducationCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-emerald-50 to-purple-50 dark:from-emerald-950/30 dark:to-purple-950/20">
      <div className="h-2 bg-gradient-to-r from-emerald-500 to-purple-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-emerald-100 dark:bg-emerald-900/40">
            <GraduationCap className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">{'学历学位'}</span>
        </div>

        <div className="space-y-2.5">
          {data.school && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学校'}</span>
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
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学历'}</span>
              <span className="text-foreground font-medium text-xs">{data.education_level}</span>
            </div>
          )}
          {data.graduation_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'毕业'}</span>
              <span className="text-foreground font-medium text-xs">{data.graduation_date}</span>
            </div>
          )}

          {(data.degree_type || data.discipline || data.award_date) && (data.school || data.major || data.education_level || data.graduation_date) && (
            <div className="border-t border-border/40 pt-2.5 mt-0.5" />
          )}

          {data.degree_type && (
            <div className="flex items-center gap-2 text-sm">
              <Award className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学位'}</span>
              <span className="text-foreground font-medium text-xs">{data.degree_type}</span>
            </div>
          )}
          {data.discipline && (
            <div className="flex items-center gap-2 text-sm">
              <BookOpen className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'学科'}</span>
              <span className="text-foreground font-medium text-xs">{data.discipline}</span>
            </div>
          )}
          {data.award_date && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'授予'}</span>
              <span className="text-foreground font-medium text-xs">{data.award_date}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
