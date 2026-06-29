"use client";

import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { X, Pencil } from "lucide-react";
import { getCertificate, CertificateData, CertTypeConfig } from "@/lib/api";
import { IdCardCard } from "./templates/id-card-card";
import { BankCardCard } from "./templates/bank-card-card";
import { GraduationCard } from "./templates/graduation-card";
import { DegreeCard } from "./templates/degree-card";
import { CertificateDialog } from "./certificate-dialog";

interface CertificateDetailProps {
  certId: number | null;
  onClose: () => void;
  onUpdate: (cert: CertificateData) => void;
  types: CertTypeConfig[];
}

const TEMPLATE_MAP: Record<string, React.ComponentType<{ data: Record<string, any> }>> = {
  id_card: IdCardCard,
  bank_card: BankCardCard,
  graduation: GraduationCard,
  degree: DegreeCard,
};

export function CertificateDetail({ certId, onClose, onUpdate, types }: CertificateDetailProps) {
  const [cert, setCert] = useState<CertificateData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editOpen, setEditOpen] = useState(false);

  useEffect(() => {
    if (certId !== null) {
      setLoading(true);
      setError("");
      getCertificate(certId)
        .then((data) => { setCert(data); setLoading(false); })
        .catch((err) => { setError(err instanceof Error ? err.message : "加载失败"); setLoading(false); });
    }
  }, [certId]);

  if (certId === null) return null;

  const typeLabel = types.find((t) => t.key === cert?.cert_type)?.label || cert?.cert_type || "";
  let parsedData: Record<string, any> = {};
  try { if (cert?.data) parsedData = JSON.parse(cert.data); } catch { /* ignore */ }

  const TemplateCard = cert ? TEMPLATE_MAP[cert.cert_type] : null;

  const handleUpdated = (updated: CertificateData) => {
    setCert(updated);
    setEditOpen(false);
    onUpdate(updated);
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in" onClick={onClose} />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-lg mx-4 animate-fade-in-up max-h-[85vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <h2 className="text-base font-semibold text-foreground">{'证件详情'}</h2>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setEditOpen(true)} className="h-8 rounded-lg text-xs font-medium gap-1">
              <Pencil className="h-3.5 w-3.5" />{'编辑'}
            </Button>
            <button onClick={onClose} className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="p-5 space-y-4 overflow-y-auto">
          {loading ? (
            <div className="space-y-3">
              <div className="h-6 w-32 shimmer bg-muted/30 rounded" />
              <div className="h-32 shimmer bg-muted/30 rounded-xl" />
            </div>
          ) : error ? (
            <p className="text-sm text-destructive">{error}</p>
          ) : cert ? (
            <>
              <div className="flex items-start justify-between">
                <div>
                  <h3 className="text-lg font-bold text-foreground">{cert.name}</h3>
                  <p className="text-sm text-muted-foreground mt-0.5">{typeLabel} · {cert.owner_name}</p>
                </div>
                <span className={`text-[10px] font-medium px-2 py-0.5 rounded-full border ${
                  cert.scope === "personal"
                    ? "bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600"
                    : "bg-blue-100 text-blue-600 border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700"
                }`}>{cert.scope === "personal" ? "个人" : "共享"}</span>
              </div>

              <div className="p-3 rounded-lg bg-muted/50 border border-border/50">
                <p className="text-[10px] text-muted-foreground uppercase tracking-wide mb-1">{'证件编号'}</p>
                <p className="text-sm font-mono text-foreground font-medium">{cert.cert_number}</p>
              </div>

              {TemplateCard && <TemplateCard data={parsedData} />}

              {cert.notes && (
                <div className="p-3 rounded-lg bg-muted/30">
                  <p className="text-[10px] text-muted-foreground uppercase tracking-wide mb-1">{'备注'}</p>
                  <p className="text-xs text-foreground">{cert.notes}</p>
                </div>
              )}

              <div className="text-[10px] text-muted-foreground space-y-0.5">
                <p>{'创建于'} {new Date(cert.created_at).toLocaleString("zh-CN")}</p>
                {cert.updated_at && <p>{'更新于'} {new Date(cert.updated_at).toLocaleString("zh-CN")}</p>}
              </div>
            </>
          ) : null}
        </div>
      </div>

      <CertificateDialog open={editOpen} cert={cert} onClose={() => setEditOpen(false)}
        onCreated={() => {}} onUpdated={handleUpdated} types={types} />
    </div>
  );

  return createPortal(dialog, document.body);
}
