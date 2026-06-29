"use client";

import { CreditCard, Building2, MapPin, Phone } from "lucide-react";

interface Props {
  data: Record<string, any>;
}

export function BankCardCard({ data }: Props) {
  return (
    <div className="rounded-xl overflow-hidden border border-border bg-gradient-to-br from-amber-50 to-orange-50 dark:from-amber-950/30 dark:to-orange-950/20">
      <div className="h-2 bg-gradient-to-r from-amber-500 to-orange-500" />
      <div className="p-5 space-y-4">
        <div className="flex items-center gap-2.5">
          <div className="flex items-center justify-center w-9 h-9 rounded-lg bg-amber-100 dark:bg-amber-900/40">
            <CreditCard className="h-4.5 w-4.5 text-amber-600 dark:text-amber-400" />
          </div>
          <div>
            <span className="text-sm font-semibold text-foreground">{'银行卡'}</span>
            {data.card_type && (
              <span className="ml-2 text-[11px] px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300">
                {data.card_type}
              </span>
            )}
          </div>
        </div>
        <div className="space-y-2.5">
          {data.bank_name && (
            <div className="flex items-center gap-2 text-sm">
              <Building2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'开户行'}</span>
              <span className="text-foreground font-medium text-xs">{data.bank_name}</span>
            </div>
          )}
          {data.branch && (
            <div className="flex items-center gap-2 text-sm">
              <MapPin className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'支行'}</span>
              <span className="text-foreground font-medium text-xs">{data.branch}</span>
            </div>
          )}
          {data.phone && (
            <div className="flex items-center gap-2 text-sm">
              <Phone className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
              <span className="text-muted-foreground text-xs w-14 shrink-0">{'手机号'}</span>
              <span className="text-foreground font-medium text-xs font-mono">{data.phone}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
