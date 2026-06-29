"use client";

import { useRef, useState, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { FileText, X, Image, Upload, Calendar } from "lucide-react";
import { createCertificate, updateCertificate, uploadCertificatePhotos, CertificateData, CertTypeConfig } from "@/lib/api";
import { DatePicker } from "@/components/ui/date-time-picker";
import { useAuth } from "@/contexts/auth-context";

interface CertificateDialogProps {
  open: boolean;
  cert: CertificateData | null;
  onClose: () => void;
  onCreated: (cert: CertificateData) => void;
  onUpdated: (cert: CertificateData) => void;
  types: CertTypeConfig[];
}

export function CertificateDialog({ open, cert, onClose, onCreated, onUpdated, types }: CertificateDialogProps) {
  const { account } = useAuth();
  const isEdit = cert !== null;

  const nameRef = useRef<HTMLInputElement>(null);
  const ownerNameRef = useRef<HTMLInputElement>(null);
  const certNumberRef = useRef<HTMLInputElement>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);

  const [certType, setCertType] = useState("id_card");
  const [typeFields, setTypeFields] = useState<Record<string, string>>({});
  const [photoFiles, setPhotoFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [datePickerField, setDatePickerField] = useState<string | null>(null);

  const activeType = types.find((t) => t.key === certType);

  useEffect(() => {
    if (open) {
      setError("");
      if (isEdit && cert) {
        setCertType(cert.cert_type);
        setPhotoFiles([]);
        let parsedData: Record<string, any> = {};
        try { if (cert.data) parsedData = JSON.parse(cert.data); } catch { /* ignore */ }
        const fields: Record<string, string> = {};
        const currentType = types.find((t) => t.key === cert.cert_type);
        if (currentType) {
          currentType.fields.forEach((f) => { fields[f.key] = parsedData[f.key] || ""; });
        }
        setTypeFields(fields);
      } else {
        setCertType("id_card");
        setTypeFields({});
        setPhotoFiles([]);
      }
    }
  }, [open]); // eslint-disable-line

  if (!open) return null;

  const handleTypeChange = (newType: string) => {
    setCertType(newType);
    setTypeFields({});
  };

  const handleFieldChange = (key: string, value: string) => {
    setTypeFields((prev) => ({ ...prev, [key]: value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = nameRef.current?.value?.trim() ?? "";
    const ownerName = ownerNameRef.current?.value?.trim() ?? "";
    const certNumber = certNumberRef.current?.value?.trim() ?? "";
    const notes = notesRef.current?.value?.trim() || undefined;

    if (!name) { setError("请输入证件名称"); return; }
    if (!ownerName) { setError("请输入持证人姓名"); return; }
    if (!certNumber) { setError("请输入证件编号"); return; }

    try {
      setSubmitting(true);
      setError("");

      const certData = {
        cert_type: certType,
        name,
        owner_name: ownerName,
        cert_number: certNumber,
        data: typeFields,
        notes,
      };

      if (isEdit && cert) {
        const updated = await updateCertificate(cert.id, certData);
        if (photoFiles.length > 0) {
          const result = await uploadCertificatePhotos(cert.id, photoFiles);
          updated.attachments = JSON.stringify(result.all);
        }
        onUpdated(updated);
      } else {
        const created = await createCertificate(certData);
        if (photoFiles.length > 0) {
          const result = await uploadCertificatePhotos(created.id, photoFiles);
          created.attachments = JSON.stringify(result.all);
        }
        onCreated(created);
      }
      onClose();
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : "操作失败，请重试";
      setError(message);
    } finally {
      setSubmitting(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in" onClick={onClose} />
      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[90vw] max-w-md mx-4 animate-fade-in-up max-h-[85vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-primary/10 dark:bg-primary/20">
              <FileText className="h-4 w-4 text-primary" />
            </div>
            <h2 className="text-base font-semibold text-foreground">{isEdit ? "编辑证件" : "添加证件"}</h2>
          </div>
          <button onClick={onClose} className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors">
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              {'证件类型'} <span className="text-destructive">*</span>
            </label>
            <div className="flex flex-wrap gap-2">
              {types.map((t) => (
                <button key={t.key} type="button" onClick={() => handleTypeChange(t.key)}
                  className={`text-xs font-medium px-3 py-1.5 rounded-lg border transition-all duration-200 ${
                    certType === t.key
                      ? "bg-primary/10 text-primary border-primary/30"
                      : "bg-background text-muted-foreground border-border hover:border-primary/40"
                  }`}>{t.label}</button>
              ))}
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">
              {'证件名称'} <span className="text-destructive">*</span>
            </label>
            <input ref={nameRef} type="text" defaultValue={isEdit ? cert?.name : ""}
              placeholder="如：张三的身份证"
              className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50" />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                {'持证人'} <span className="text-destructive">*</span>
              </label>
              <input ref={ownerNameRef} type="text" defaultValue={isEdit ? cert?.owner_name : ""}
                placeholder="姓名"
                className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50" />
            </div>
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                {'证件编号'} <span className="text-destructive">*</span>
              </label>
              <input ref={certNumberRef} type="text" defaultValue={isEdit ? cert?.cert_number : ""}
                placeholder="编号"
                className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm font-mono transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50" />
            </div>
          </div>

          {activeType && activeType.fields.length > 0 && (
            <div className="p-3.5 rounded-lg bg-muted/50 border border-border/50 space-y-3">
              <p className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
                {activeType.label}{'信息'}
              </p>
              {activeType.fields.map((field) => (
                <div key={field.key}>
                  <label className="block text-sm font-medium text-foreground mb-1.5">{field.label}</label>
                  {field.type === "select" && field.options ? (
                    <select value={typeFields[field.key] || ""}
                      onChange={(e) => handleFieldChange(field.key, e.target.value)}
                      className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50">
                      <option value="">{'请选择'}</option>
                      {field.options.map((opt) => (<option key={opt} value={opt}>{opt}</option>))}
                    </select>
                  ) : field.type === "textarea" ? (
                    <textarea value={typeFields[field.key] || ""}
                      onChange={(e) => handleFieldChange(field.key, e.target.value)} rows={2}
                      className="flex w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none" />
                  ) : field.type === "date" ? (
                    <button
                      type="button"
                      onClick={() => setDatePickerField(field.key)}
                      className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 items-center gap-2"
                    >
                      <Calendar className="h-4 w-4 text-muted-foreground shrink-0" />
                      <span className={typeFields[field.key] ? "text-foreground" : "text-muted-foreground/50"}>
                        {typeFields[field.key] || "选择日期"}
                      </span>
                    </button>
                  ) : (
                    <input type="text"
                      value={typeFields[field.key] || ""}
                      onChange={(e) => handleFieldChange(field.key, e.target.value)}
                      className="flex h-10 w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50" />
                  )}
                </div>
              ))}
            </div>
          )}

          {/* 照片上传 */}
          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">{'证件照片'}</label>
            <label className="flex items-center gap-2 cursor-pointer px-3 py-2 rounded-lg border border-dashed border-border/60 bg-muted/20 hover:border-primary/40 transition-all duration-200">
              <Upload className="h-4 w-4 text-muted-foreground" />
              <span className="text-xs text-muted-foreground">
                {photoFiles.length > 0 ? `已选择 ${photoFiles.length} 张` : "点击选择照片"}
              </span>
              <input
                type="file"
                accept="image/*"
                multiple
                onChange={(e) => setPhotoFiles(e.target.files ? Array.from(e.target.files) : [])}
                className="hidden"
              />
            </label>
            {photoFiles.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {photoFiles.map((f, i) => (
                  <span key={i} className="text-[10px] px-1.5 py-0.5 rounded bg-primary/10 text-primary truncate max-w-[120px]">{f.name}</span>
                ))}
              </div>
            )}
          </div>

          <div>
            <label className="block text-sm font-medium text-foreground mb-1.5">{'备注'}</label>
            <textarea ref={notesRef} rows={2} defaultValue={isEdit ? cert?.notes ?? "" : ""}
              placeholder="选填"
              className="flex w-full rounded-lg border border-input bg-background px-4 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none" />
          </div>

          {error && <p className="text-sm text-destructive font-medium">{error}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={onClose}>{'取消'}</Button>
            <Button type="submit" disabled={submitting}>{submitting ? "保存中..." : isEdit ? "保存" : "添加"}</Button>
          </div>
        </form>

        {/* DatePicker (renders inside dialog, Portal handles stacking) */}
        <DatePicker
          open={datePickerField !== null}
          onClose={() => setDatePickerField(null)}
          onConfirm={(dateStr) => {
            if (datePickerField) handleFieldChange(datePickerField, dateStr);
          }}
          defaultValue={datePickerField ? typeFields[datePickerField] || undefined : undefined}
        />
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
