"use client";

/* eslint-disable @next/next/no-img-element */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  createDish,
  updateDish,
  uploadMenuImage,
  menuFileUrl,
  type DishData,
} from "@/lib/api";
import { prepareImageForUpload } from "@/lib/image-utils";
import { showToast } from "@/lib/toast";
import { Button } from "@/components/ui/button";
import { ImagePreview } from "@/components/ui/image-preview";
import { DISH_CATEGORIES, CATEGORY_STYLES } from "./menu-constants";
import {
  ImagePlus,
  Loader2,
  Plus,
  Trash2,
  Upload,
  Utensils,
  X,
} from "lucide-react";

interface IngredientRow {
  name: string;
  amount: string;
}

interface DishDialogProps {
  open: boolean;
  dish: DishData | null;
  onClose: () => void;
  onSaved: (dish: DishData, created: boolean) => void;
}

const INPUT_CLASS =
  "flex h-10 rounded-lg border border-input bg-background px-3.5 py-2 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50";

const EMPTY_INGREDIENT: IngredientRow = { name: "", amount: "" };

export function DishDialog({ open, dish, onClose, onSaved }: DishDialogProps) {
  const isEdit = !!dish;
  const fileRef = useRef<HTMLInputElement>(null);

  const [name, setName] = useState("");
  const [category, setCategory] = useState("other");
  const [description, setDescription] = useState("");
  const [imageUrl, setImageUrl] = useState("");
  const [ingredients, setIngredients] = useState<IngredientRow[]>([
    { ...EMPTY_INGREDIENT },
  ]);
  const [tagsInput, setTagsInput] = useState("");
  const [available, setAvailable] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  // 弹窗打开时重置/填充表单
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (!open) return;
    setName(dish?.name ?? "");
    setCategory(dish?.category ?? "other");
    setDescription(dish?.description ?? "");
    setImageUrl(dish?.image_url ?? "");
    setIngredients(
      dish?.ingredients?.length
        ? dish.ingredients.map((item) => ({
            name: item.name,
            amount: item.amount ?? "",
          }))
        : [{ ...EMPTY_INGREDIENT }]
    );
    setTagsInput(dish?.tags?.join(" ") ?? "");
    setAvailable(dish?.available ?? true);
    setUploading(false);
    setSubmitting(false);
    setError("");
  }, [open, dish]);
  /* eslint-enable react-hooks/set-state-in-effect */

  if (!open) return null;

  const handleFileChange = async (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    try {
      setUploading(true);
      setError("");
      // 手机拍的照片通常几 MB，先压缩到 1MB 以内再上传，
      // 避免被公网 Nginx 的请求体大小限制直接 413 拒绝
      const prepared = await prepareImageForUpload(file);
      const result = await uploadMenuImage(prepared);
      setImageUrl(result.url);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : "图片上传失败，请重试";
      setError(message);
      // 上传控件在弹窗顶部、错误段落在最底部，手机上的可视区域可能看不到，
      // 用全局 Toast 保证失败原因可见
      showToast(message, "error", 4000);
    } finally {
      setUploading(false);
    }
  };

  const updateIngredient = (
    index: number,
    field: keyof IngredientRow,
    value: string
  ) => {
    setIngredients((prev) =>
      prev.map((item, i) => (i === index ? { ...item, [field]: value } : item))
    );
  };

  const removeIngredient = (index: number) => {
    setIngredients((prev) =>
      prev.length <= 1 ? [{ ...EMPTY_INGREDIENT }] : prev.filter((_, i) => i !== index)
    );
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleanName = name.trim();
    if (!cleanName) {
      setError("请输入菜名");
      return;
    }

    const cleanedIngredients = ingredients
      .map((item) => ({
        name: item.name.trim(),
        amount: item.amount.trim() || null,
      }))
      .filter((item) => item.name);

    const tags = tagsInput
      .split(/[\s,，、]+/)
      .map((tag) => tag.trim())
      .filter(Boolean)
      .slice(0, 10);

    const payload = {
      name: cleanName,
      category,
      description: description.trim() || null,
      image_url: imageUrl || null,
      ingredients: cleanedIngredients,
      tags,
      available,
    };

    try {
      setSubmitting(true);
      setError("");
      const saved = isEdit && dish
        ? await updateDish(dish.id, payload)
        : await createDish(payload);
      onSaved(saved, !isEdit);
      onClose();
    } catch (err) {
      const message = err instanceof Error ? err.message : "保存失败，请重试";
      setError(message);
      showToast(message, "error", 4000);
    } finally {
      setSubmitting(false);
    }
  };

  const dialog = (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/40 backdrop-blur-sm animate-fade-in"
        onClick={() => {
          if (!submitting && !uploading) onClose();
        }}
      />

      <div className="relative z-10 bg-background border border-border rounded-xl shadow-lg w-[92vw] max-w-lg mx-4 max-h-[90vh] flex flex-col animate-fade-in-up">
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center justify-center w-8 h-8 rounded-lg bg-orange-100 dark:bg-orange-900/40">
              <Utensils className="h-4 w-4 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">
                {isEdit ? "编辑菜品" : "上传菜品"}
              </h2>
              <p className="text-[11px] text-muted-foreground">
                把拿手菜和材料放进菜单库，家人就能点单啦
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={submitting || uploading}
            className="h-8 w-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted transition-colors disabled:opacity-40"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Form */}
        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto">
          <div className="p-5 space-y-4">
            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                菜名 <span className="text-destructive">*</span>
              </label>
              <input
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="例如：番茄炒蛋"
                autoFocus
                maxLength={100}
                className={`${INPUT_CLASS} w-full`}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                分类
              </label>
              <div className="grid grid-cols-4 gap-1.5">
                {DISH_CATEGORIES.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    onClick={() => setCategory(item.value)}
                    className={`px-2 py-2 rounded-lg text-xs font-medium border transition-all duration-150 ${
                      category === item.value
                        ? CATEGORY_STYLES[item.value]
                        : "bg-background text-muted-foreground border-border hover:border-primary/40"
                    }`}
                  >
                    <span className="mr-1">{item.emoji}</span>
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                菜品图片
              </label>
              <div className="flex items-start gap-3">
                <div className="relative h-24 w-24 shrink-0 rounded-xl border border-dashed border-border bg-muted/30 overflow-hidden flex items-center justify-center">
                  {imageUrl ? (
                    <ImagePreview
                      src={menuFileUrl(imageUrl)}
                      alt="菜品图片"
                      label="查看菜品大图"
                      className="block h-full w-full cursor-zoom-in"
                    >
                      <img
                        src={menuFileUrl(imageUrl)}
                        alt="菜品预览"
                        className="h-full w-full object-cover"
                      />
                    </ImagePreview>
                  ) : (
                    <ImagePlus className="h-6 w-6 text-muted-foreground/25" />
                  )}
                  {uploading && (
                    <div className="absolute inset-0 bg-background/70 flex items-center justify-center">
                      <Loader2 className="h-5 w-5 animate-spin text-primary" />
                    </div>
                  )}
                </div>
                <div className="flex-1 min-w-0 space-y-2">
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => fileRef.current?.click()}
                      disabled={uploading || submitting}
                      className="gap-1.5"
                    >
                      {uploading ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Upload className="h-3.5 w-3.5" />
                      )}
                      {uploading ? "上传中..." : imageUrl ? "更换图片" : "上传图片"}
                    </Button>
                    {imageUrl && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setImageUrl("")}
                        disabled={uploading || submitting}
                        className="gap-1.5 text-destructive hover:text-destructive"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        移除
                      </Button>
                    )}
                  </div>
                  <p className="text-[11px] text-muted-foreground/60 leading-relaxed">
                    支持 JPG / PNG / WebP / GIF，大图会自动压缩后上传
                  </p>
                </div>
              </div>
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={handleFileChange}
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                菜品介绍
              </label>
              <textarea
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                placeholder="口味、做法或想说的话，可留空"
                rows={3}
                maxLength={1000}
                className="flex w-full rounded-lg border border-input bg-background px-3.5 py-2.5 text-sm transition-all duration-150 placeholder:text-muted-foreground/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/20 focus-visible:border-ring/50 resize-none"
              />
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="block text-sm font-medium text-foreground">
                  材料
                </label>
                <span className="text-[11px] text-muted-foreground/60">
                  用于生成购物清单
                </span>
              </div>
              <div className="space-y-2">
                {ingredients.map((item, index) => (
                  <div key={index} className="flex items-center gap-2">
                    <input
                      type="text"
                      value={item.name}
                      onChange={(event) =>
                        updateIngredient(index, "name", event.target.value)
                      }
                      placeholder="材料名称，如：番茄"
                      maxLength={50}
                      className={`${INPUT_CLASS} flex-1 min-w-0`}
                    />
                    <input
                      type="text"
                      value={item.amount}
                      onChange={(event) =>
                        updateIngredient(index, "amount", event.target.value)
                      }
                      placeholder="用量"
                      maxLength={20}
                      className={`${INPUT_CLASS} w-24 shrink-0`}
                    />
                    <button
                      type="button"
                      onClick={() => removeIngredient(index)}
                      className="h-9 w-9 shrink-0 rounded-lg flex items-center justify-center text-muted-foreground/50 hover:text-destructive hover:bg-destructive/10 transition-colors"
                      aria-label="删除材料"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>
                ))}
              </div>
              {ingredients.length < 20 && (
                <button
                  type="button"
                  onClick={() =>
                    setIngredients((prev) => [...prev, { ...EMPTY_INGREDIENT }])
                  }
                  className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-primary hover:text-primary-hover transition-colors"
                >
                  <Plus className="h-3.5 w-3.5" />
                  添加材料
                </button>
              )}
            </div>

            <div>
              <label className="block text-sm font-medium text-foreground mb-1.5">
                标签
              </label>
              <input
                type="text"
                value={tagsInput}
                onChange={(event) => setTagsInput(event.target.value)}
                placeholder="用空格或逗号分隔，如：下饭 快手 微辣"
                className={`${INPUT_CLASS} w-full`}
              />
            </div>

            <div className="flex items-center justify-between rounded-lg border border-border/60 bg-muted/20 px-3.5 py-3">
              <div>
                <p className="text-sm font-medium text-foreground">
                  可点（上架）
                </p>
                <p className="text-[11px] text-muted-foreground mt-0.5">
                  关闭后仍在菜单库可见，但家人不能点这道菜
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={available}
                aria-label="是否可点"
                onClick={() => setAvailable((prev) => !prev)}
                className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-200 ${
                  available ? "bg-emerald-500" : "bg-muted-foreground/30"
                }`}
              >
                <span
                  className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all duration-200 ${
                    available ? "left-[22px]" : "left-0.5"
                  }`}
                />
              </button>
            </div>

            <div className="rounded-lg border border-border/60 bg-muted/20 px-3.5 py-3">
              <p className="text-sm font-medium text-foreground">
                家庭共享菜单库
              </p>
              <p className="mt-0.5 text-[11px] text-muted-foreground">
                菜品只属于家庭组，家里任何人都可以上传、修改和下架。
              </p>
            </div>

            {error && (
              <p className="text-sm text-destructive font-medium">{error}</p>
            )}
          </div>

          {/* Footer */}
          <div className="flex justify-end gap-2 px-5 py-3 border-t border-border bg-background sticky bottom-0">
            <Button
              type="button"
              variant="ghost"
              onClick={onClose}
              disabled={submitting || uploading}
            >
              取消
            </Button>
            <Button type="submit" disabled={submitting || uploading}>
              {submitting
                ? "保存中..."
                : isEdit
                  ? "保存修改"
                  : "加入菜单库"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
