"use client";

import { IdCard, Calendar, MapPin, Shield } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function IdCardCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-blue-50 to-indigo-50 dark:from-blue-950/30 dark:to-indigo-950/20">
      <div className="h-2 bg-gradient-to-r from-blue-500 to-indigo-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-blue-100 dark:bg-blue-900/40">
            <IdCard className="h-4.5 w-4.5 text-blue-600 dark:text-blue-400" />
          </div>
          <span className="text-sm font-semibold text-foreground">{'身份证'}</span>
        </div>
        <div className="space-y-2.5">
          {data.issuing_authority && (
            <div className="flex items-center gap-2 text-sm">
              <Shield className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'签发机关'}</span>
              <span className="text-foreground font-medium text-xs">{data.issuing_authority}</span>
            </div>
          )}
          {(data.valid_from || data.valid_to) && (
            <div className="flex items-center gap-2 text-sm">
              <Calendar className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'有效期'}</span>
              <span className="text-foreground font-medium text-xs">
                {data.valid_from || "—"} {'至'} {data.valid_to || "长期"}
              </span>
            </div>
          )}
          {data.address && (
            <div className="flex items-center gap-2 text-sm">
              <MapPin className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'住址'}</span>
              <span className="text-foreground font-medium text-xs">{data.address}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
