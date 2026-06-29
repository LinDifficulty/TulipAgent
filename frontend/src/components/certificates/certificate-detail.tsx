"use client";

import { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { X, Pencil, Image, Upload, Trash2 } from "lucide-react";
import { getCertificate, CertificateData, CertTypeConfig, getCertificatePhotoUrl, uploadCertificatePhotos, deleteCertificatePhoto } from "@/lib/api";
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
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState("");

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

  // 解析照片列表
  let photos: string[] = [];
  try { if (cert?.attachments) photos = JSON.parse(cert.attachments); } catch { /* ignore */ }

  const handleUploadPhotos = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0 || !cert) return;
    try {
      setUploading(true);
      setUploadError("");
      const result = await uploadCertificatePhotos(cert.id, Array.from(files));
      setCert({ ...cert, attachments: JSON.stringify(result.all) });
      e.target.value = "";
    } catch (err: unknown) {
      setUploadError(err instanceof Error ? err.message : "上传失败");
    } finally {
      setUploading(false);
    }
  };

  const handleDeletePhoto = async (filename: string) => {
    if (!cert) return;
    try {
      await deleteCertificatePhoto(cert.id, filename);
      const updated = photos.filter((p) => p !== filename);
      setCert({ ...cert, attachments: updated.length > 0 ? JSON.stringify(updated) : null });
    } catch (err: unknown) {
      setUploadError(err instanceof Error ? err.message : "删除失败");
    }
  };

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
              </div>

              <div className="p-3 rounded-lg bg-muted/50 border border-border/50">
                <p className="text-[10px] text-muted-foreground uppercase tracking-wide mb-1">{'证件编号'}</p>
                <p className="text-sm font-mono text-foreground font-medium">{cert.cert_number}</p>
              </div>

              {TemplateCard && <TemplateCard data={parsedData} />}

              {/* 照片区域 */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">{'证件照片'}</p>
                  <label className={`cursor-pointer inline-flex items-center gap-1 text-[11px] font-medium px-2 py-1 rounded-lg border transition-all duration-200 ${
                    uploading ? "opacity-50 pointer-events-none" : "bg-background text-muted-foreground border-border hover:border-primary/40 hover:text-primary"
                  }`}>
                    <Upload className="h-3 w-3" />
                    {uploading ? "上传中..." : "上传"}
                    <input type="file" accept="image/*" multiple onChange={handleUploadPhotos} className="hidden" disabled={uploading} />
                  </label>
                </div>

                {uploadError && <p className="text-xs text-destructive">{uploadError}</p>}

                {photos.length > 0 ? (
                  <div className="grid grid-cols-3 gap-2">
                    {photos.map((filename) => (
                      <div key={filename} className="group relative aspect-square rounded-lg overflow-hidden border border-border/50 bg-muted">
                        <img
                          src={getCertificatePhotoUrl(cert.id, filename)}
                          alt="证件照片"
                          className="w-full h-full object-cover"
                          onError={(e) => { (e.target as HTMLImageElement).src = "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='100' height='100'><rect fill='%23f1f5f9' width='100' height='100'/><text x='50' y='55' text-anchor='middle' fill='%2394a3b8' font-size='12'>加载失败</text></svg>"; }}
                        />
                        <button
                          onClick={() => handleDeletePhoto(filename)}
                          className="absolute top-1 right-1 p-1 rounded-md bg-black/50 text-white opacity-0 group-hover:opacity-100 transition-opacity duration-200 hover:bg-red-500/80"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="flex flex-col items-center justify-center py-6 rounded-lg border border-dashed border-border/60 bg-muted/20 text-muted-foreground">
                    <Image className="h-6 w-6 mb-1.5 opacity-30" />
                    <p className="text-[11px]">{'暂无照片'}</p>
                  </div>
                )}
              </div>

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
