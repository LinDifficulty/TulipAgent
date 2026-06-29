"use client";

import { useState, useEffect, useCallback } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { FileText, Trash2, Plus, Pencil } from "lucide-react";
import {
  getCertificates,
  getCertificateTypes,
  deleteCertificate,
  CertificateData,
  CertTypeConfig,
} from "@/lib/api";
import { useAuth } from "@/contexts/auth-context";
import { emitDataChange, useDataChangeListener } from "@/lib/data-events";
import { CertificateDialog } from "./certificate-dialog";
import { CertificateDetail } from "./certificate-detail";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const TYPE_COLORS: Record<string, { color: string; bg: string }> = {
  id_card: { color: "text-blue-600 dark:text-blue-400", bg: "bg-blue-100 dark:bg-blue-900/40" },
  bank_card: { color: "text-amber-600 dark:text-amber-400", bg: "bg-amber-100 dark:bg-amber-900/40" },
  graduation: { color: "text-emerald-600 dark:text-emerald-400", bg: "bg-emerald-100 dark:bg-emerald-900/40" },
  degree: { color: "text-purple-600 dark:text-purple-400", bg: "bg-purple-100 dark:bg-purple-900/40" },
};

export function CertificateList() {
  const { account, isAdmin } = useAuth();
  const [certificates, setCertificates] = useState<CertificateData[]>([]);
  const [types, setTypes] = useState<CertTypeConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editCert, setEditCert] = useState<CertificateData | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);
  const [typeFilter, setTypeFilter] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const loadCertificates = useCallback(async () => {
    try {
      setLoading(true);
      const data = await getCertificates({ cert_type: typeFilter || undefined });
      setCertificates(data);
    } catch (error) {
      console.error("加载证件失败:", error);
    } finally {
      setLoading(false);
    }
  }, [typeFilter]);

  const loadTypes = useCallback(async () => {
    try {
      const data = await getCertificateTypes();
      setTypes(data);
    } catch (error) {
      console.error("加载证件类型失败:", error);
    }
  }, []);

  useEffect(() => { loadCertificates(); }, [loadCertificates]);
  useEffect(() => { loadTypes(); }, [loadTypes]);
  useDataChangeListener("certificates", loadCertificates);

  const handleDelete = async (id: number) => { setConfirmDeleteId(id); };

  const handleConfirmDelete = async () => {
    const id = confirmDeleteId;
    if (id === null) return;
    setConfirmDeleteId(null);
    try {
      await deleteCertificate(id);
      setCertificates((prev) => prev.filter((c) => c.id !== id));
      emitDataChange("certificates");
    } catch (error) {
      console.error("删除失败:", error);
    }
  };

  const handleCreated = (cert: CertificateData) => {
    setCertificates((prev) => [cert, ...prev]);
    emitDataChange("certificates");
  };

  const handleUpdated = (cert: CertificateData) => {
    setCertificates((prev) => prev.map((c) => (c.id === cert.id ? cert : c)));
    emitDataChange("certificates");
  };

  const getTypeLabel = (key: string) => types.find((t) => t.key === key)?.label || key;

  return (
    <>
      <Card className="card-hover overflow-hidden">
        <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-3">
          <CardTitle className="flex items-center gap-2.5 text-[15px] md:text-base font-semibold text-render-optimized">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
              <FileText className="h-4 w-4 text-primary" />
            </div>
            {'证件档案'}
          </CardTitle>
          <Button size="sm" onClick={() => setDialogOpen(true)} className="h-8 rounded-lg text-xs font-medium px-3 gap-1">
            <Plus className="h-3.5 w-3.5" />{'添加'}
          </Button>
        </CardHeader>

        <div className="px-5 pb-2">
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => setTypeFilter(null)}
              className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-all duration-200 ${
                typeFilter === null ? "bg-primary/10 text-primary border-primary/30" : "bg-background text-muted-foreground border-border hover:border-primary/40"
              }`}
            >{'全部'}</button>
            {types.map((t) => (
              <button
                key={t.key}
                onClick={() => setTypeFilter(typeFilter === t.key ? null : t.key)}
                className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition-all duration-200 ${
                  typeFilter === t.key ? "bg-primary/10 text-primary border-primary/30" : "bg-background text-muted-foreground border-border hover:border-primary/40"
                }`}
              >{t.label}</button>
            ))}
          </div>
        </div>

        <CardContent>
          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((i) => (<div key={i} className="h-20 rounded-lg shimmer bg-muted/30" />))}
            </div>
          ) : certificates.length === 0 ? (
            <div className="text-center py-8">
              <div className="inline-flex items-center justify-center w-14 h-14 rounded-2xl bg-muted mb-3">
                <FileText className="h-7 w-7 text-muted-foreground/25" />
              </div>
              <p className="text-muted-foreground text-sm font-normal">{'暂保证件'}</p>
              <p className="text-muted-foreground/60 text-xs mt-1">{'添加证件信息，方便随时查阅'}</p>
            </div>
          ) : (
            <div className="space-y-2">
              {certificates.map((cert, i) => {
                const colors = TYPE_COLORS[cert.cert_type] || { color: "text-slate-600", bg: "bg-slate-100" };
                return (
                  <div
                    key={cert.id}
                    className="group relative p-3.5 rounded-lg border border-border/50 bg-background hover:bg-muted/40 transition-all duration-200 animate-fade-in-up cursor-pointer"
                    style={{ animationDelay: `${i * 60}ms` }}
                    onClick={() => setDetailId(cert.id)}
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2">
                          <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full whitespace-nowrap ${colors.bg} ${colors.color}`}>
                            {getTypeLabel(cert.cert_type)}
                          </span>
                          <h4 className="font-semibold text-[13px] truncate text-foreground text-render-optimized">{cert.name}</h4>
                        </div>
                        <p className="text-[11px] text-muted-foreground mt-1.5">{cert.owner_name} · {cert.cert_number}</p>
                      </div>
                      {(cert.created_by === String(account?.id) || isAdmin) && (
                        <div className="flex items-center gap-1 shrink-0">
                          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-blue-50 hover:text-blue-500 dark:hover:bg-blue-950/40"
                            onClick={(e) => { e.stopPropagation(); setEditCert(cert); }}>
                            <Pencil className="h-3.5 w-3.5" />
                          </Button>
                          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-lg opacity-100 md:opacity-0 md:group-hover:opacity-100 transition-all duration-200 hover:bg-destructive/10 hover:text-destructive"
                            onClick={(e) => { e.stopPropagation(); handleDelete(cert.id); }}>
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5 mt-2">
                      <span className={`inline-flex items-center text-[10px] font-medium px-1.5 py-0.5 rounded-full whitespace-nowrap border ${
                        cert.scope === "personal"
                          ? "bg-slate-100 text-slate-600 border-slate-300 dark:bg-slate-800/40 dark:text-slate-400 dark:border-slate-600"
                          : cert.created_by === String(account?.id)
                          ? "bg-blue-100 text-blue-600 border-blue-300 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-700"
                          : "bg-teal-100 text-teal-600 border-teal-300 dark:bg-teal-900/30 dark:text-teal-400 dark:border-teal-700"
                      }`}>
                        {cert.scope === "personal" ? "个人" : cert.created_by === String(account?.id) ? "共享" : "组内共享"}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </CardContent>
      </Card>

      <CertificateDialog open={dialogOpen || !!editCert} cert={editCert} onClose={() => { setDialogOpen(false); setEditCert(null); }}
        onCreated={handleCreated} onUpdated={handleUpdated} types={types} />

      <CertificateDetail certId={detailId} onClose={() => setDetailId(null)} onUpdate={handleUpdated} types={types} />

      <ConfirmDialog open={confirmDeleteId !== null} onClose={() => setConfirmDeleteId(null)} onConfirm={handleConfirmDelete}
        variant="danger" title="删除证件" message="确定删除这个证件吗？" />
    </>
  );
}
