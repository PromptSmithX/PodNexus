"use client";
import Image from "next/image";
import type { Schema } from "@/lib/api/queries";
import { Badge, Empty, date, label, value } from "./common";

type Field = Schema<"PersonalizationField">;
type Option = Schema<"PersonalizationOption">;

const coverageDescriptions: Record<Schema<"Coverage">, string> = {
  not_attempted: "Chưa thử thu thập cấu trúc cá nhân hóa.",
  partial:
    "Chỉ thu thập được một phần các nhánh/tùy chọn; có thể còn nhánh chưa khám phá.",
  complete_for_observed_scope:
    "Đầy đủ trong phạm vi các nhánh đã quan sát (không khẳng định toàn bộ tổ hợp).",
  failed: "Thu thập cấu trúc cá nhân hóa thất bại.",
};

export function escapeFieldKey(key: string): string {
  return key
    .replaceAll("%", "%25")
    .replaceAll("[", "%5B")
    .replaceAll("]", "%5D");
}

function formatCondition(input: unknown): string {
  if (input === null || input === undefined) return "";
  if (typeof input === "string") return input;
  if (typeof input === "object" && !Array.isArray(input)) {
    return Object.entries(input as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${String(v)}`)
      .join(", ");
  }
  return JSON.stringify(input);
}

function resolveGroupLabel(field: Field): string {
  if (field.parent_group?.trim()) {
    const base =
      field.index != null && !field.parent_group.includes(`#${field.index}`)
        ? `${field.parent_group} #${field.index}`
        : field.parent_group;
    return field.repeat_by ? `${base} · Lặp theo: ${field.repeat_by}` : base;
  }
  if (field.repeat_by) {
    const hashMatch = field.label_raw?.match(/#(\d+)/);
    const idx = field.index ?? (hashMatch ? Number(hashMatch[1]) : 1);
    const base =
      field.repeat_by === "people_count" ||
      field.repeat_by === "member_count" ||
      field.key.startsWith("person.")
        ? `Person #${idx}`
        : `${field.repeat_by} #${idx}`;
    return `${base} · Lặp theo: ${field.repeat_by}`;
  }
  return "Chung";
}

function renderOption(option: Option | string | number, index: number) {
  if (typeof option === "object" && option !== null) {
    const primary = option.label_raw ?? value(option.value_raw);
    const rawVal =
      option.label_raw != null &&
      option.value_raw != null &&
      String(option.value_raw) !== option.label_raw
        ? ` (${String(option.value_raw)})`
        : "";
    return (
      <li key={index} lang="en" className="flex flex-wrap items-center gap-2">
        <span>
          {primary}
          {rawVal}
        </span>
        {option.selected === true && (
          <span className="badge badge-ok">Đã chọn</span>
        )}
      </li>
    );
  }
  return (
    <li key={index} lang="en">
      {value(option)}
    </li>
  );
}

function resolveFieldLabel(field: Field): string {
  const raw = field.label_raw?.trim();
  if (!raw || /^\d+$/.test(raw)) {
    return field.key;
  }
  return raw;
}

function FieldCard({
  field,
  onField,
}: {
  field: Field;
  onField?: (fieldPath: string) => void;
}) {
  const fieldPath = `personalization.fields[${escapeFieldKey(field.key)}]`;
  const hasConstraints =
    field.max_length != null ||
    (field.constraints != null && Object.keys(field.constraints).length > 0);

  return (
    <article className="rounded-md border border-neutral-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="font-medium" lang="en">
          {onField ? (
            <button
              type="button"
              className="text-link text-left"
              onClick={() => onField(fieldPath)}
              title={`Xem bằng chứng: ${fieldPath}`}
            >
              {resolveFieldLabel(field)}
            </button>
          ) : (
            resolveFieldLabel(field)
          )}
        </h3>
        {onField && (
          <button
            type="button"
            className="text-link text-xs"
            onClick={() => onField(fieldPath)}
          >
            Bằng chứng
          </button>
        )}
      </div>
      <dl className="detail-list mt-3">
        <dt>Khóa / loại</dt>
        <dd>
          <code>{field.key}</code> · {field.type}
        </dd>
        <dt>Bắt buộc</dt>
        <dd>{value(field.required)}</dd>
        <dt>Tùy chọn</dt>
        <dd>
          {field.options == null ? (
            "chưa quan sát"
          ) : field.options.length === 0 ? (
            "không có lựa chọn (đã quan sát)"
          ) : (
            <>
              <span>{field.options.length} tùy chọn</span>
              <ul className="mt-2 list-inside list-disc space-y-1">
                {field.options.map((option, i) => renderOption(option, i))}
              </ul>
            </>
          )}
        </dd>
        <dt>Phạm vi tùy chọn</dt>
        <dd>{label(field.options_status)}</dd>
        <dt>Giới hạn & ràng buộc</dt>
        <dd>
          {hasConstraints ? (
            <span>
              {field.max_length != null
                ? `max_length: ${field.max_length}`
                : ""}
              {field.max_length != null &&
              field.constraints &&
              Object.keys(field.constraints).length > 0
                ? " · "
                : ""}
              {field.constraints && Object.keys(field.constraints).length > 0
                ? JSON.stringify(field.constraints)
                : ""}
            </span>
          ) : (
            value(null)
          )}
        </dd>
        <dt>Giá trị mặc định</dt>
        <dd>{value(field.default_value)}</dd>
        <dt>Điều kiện đã quan sát</dt>
        <dd>
          {field.visible_when != null
            ? formatCondition(field.visible_when)
            : value(null)}
        </dd>
        <dt>Đường đã quan sát</dt>
        <dd>{value(field.observed_in_path)}</dd>
      </dl>
    </article>
  );
}

function NormalizedTree({
  fields,
  onField,
}: {
  fields: Schema<"NormalizedPersonalizationField">[];
  onField?: (fieldPath: string) => void;
}) {
  const optionIds = new Set(
    fields.flatMap((f) => (f.options ?? []).map((o) => o.id)),
  );
  function branch(
    field: Schema<"NormalizedPersonalizationField">,
    ancestors: Set<string>,
  ): React.ReactNode {
    if (ancestors.has(field.id)) return null;
    const next = new Set([...ancestors, field.id]);
    return (
      <article
        key={field.id}
        className="rounded-md border border-neutral-200 p-3 space-y-2"
      >
        <div className="flex gap-2 items-center">
          <button
            type="button"
            className="font-medium text-left"
            onClick={() =>
              onField?.(
                `personalization.fields[${escapeFieldKey(field.field_key)}]`,
              )
            }
          >
            {field.label}
          </button>
          {field.is_repeatable && (
            <span className="badge">
              x{field.repeat_min}..{field.repeat_max}
            </span>
          )}
        </div>
        <p className="text-xs text-neutral-500">
          {field.field_type}
          {field.required ? " · Bắt buộc" : ""}
          {field.max_length != null
            ? ` · Tối đa ${field.max_length} ký tự`
            : ""}
        </p>
        {field.placeholder && <p>{field.placeholder}</p>}
        {field.default_value != null && <p>Mặc định: {field.default_value}</p>}
        <ul className="space-y-2">
          {(field.options ?? []).map((option) => {
            const children = fields.filter(
              (child) => child.parent_option_id === option.id,
            );
            return (
              <li
                key={option.id}
                className="border-l-2 border-neutral-200 pl-3"
              >
                <div className="flex items-center gap-2">
                  {/* CDN swatches are remote URL metadata, served directly without object storage. */}
                  {option.image_url && (
                    <Image
                      src={option.image_url}
                      alt={option.label}
                      loading="lazy"
                      width={48}
                      height={48}
                      unoptimized
                      className="h-12 w-12 object-contain"
                    />
                  )}
                  <span lang="en">{option.label}</span>
                  {option.is_default && <span className="badge">Mặc định</span>}
                </div>
                {children.length > 0 && (
                  <div className="mt-2 space-y-2">
                    {children.map((child) => branch(child, next))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </article>
    );
  }
  return (
    <div className="space-y-3">
      {fields
        .filter(
          (f) => !f.parent_option_id || !optionIds.has(f.parent_option_id),
        )
        .map((f) => branch(f, new Set()))}
    </div>
  );
}

export function PersonalizationTree({
  data,
  onField,
}: {
  data: Schema<"PersonalizationResponse">;
  onField?: (fieldPath: string) => void;
}) {
  const schema = data.personalization;
  if (data.fields?.length)
    return (
      <div className="space-y-4">
        <div className="flex gap-2">
          <Badge status={data.data_origin} />
          {data.has_photo_upload ? (
            <span className="badge badge-warn">Upload Photo (Loại)</span>
          ) : data.is_prompt_eligible ? (
            <span className="badge badge-ok">Hợp lệ tạo prompt</span>
          ) : null}
        </div>
        <NormalizedTree fields={data.fields} onField={onField} />
      </div>
    );
  if (!schema) {
    return (
      <Empty>
        Cá nhân hóa chưa quan sát. Có thể chạy fixture với mức thu thập
        personalization.
      </Empty>
    );
  }

  const groups = new Map<string, Field[]>();
  schema.fields?.forEach((field) => {
    const group = resolveGroupLabel(field);
    groups.set(group, [...(groups.get(group) ?? []), field]);
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <Badge status={data.data_origin} />
        <Badge status={schema.coverage} />
        <span className="text-sm text-neutral-600">
          {coverageDescriptions[schema.coverage]}
        </span>
      </div>
      <p className="text-sm">
        Phiên bản: {value(data.version)} · Cập nhật: {date(data.captured_at)} ·
        Có cá nhân hóa: {value(schema.has_personalization)} · Có live preview:{" "}
        {value(schema.has_live_preview)}
      </p>
      <p className="notice">
        Đây là trình kiểm tra cấu trúc dữ liệu (inspector), không phải bản xem
        trước trực tiếp (live preview) của cửa hàng. Phạm vi chỉ phản ánh các
        nhánh đã quan sát.
      </p>

      {!groups.size && <Empty>Chưa quan sát trường cá nhân hóa.</Empty>}

      {[...groups.entries()].map(([group, fields]) => {
        const directFields = fields.filter((f) => f.visible_when == null);
        const branches = new Map<string, Field[]>();
        fields
          .filter((f) => f.visible_when != null)
          .forEach((f) => {
            const branchKey = formatCondition(f.visible_when);
            branches.set(branchKey, [...(branches.get(branchKey) ?? []), f]);
          });

        return (
          <details className="panel" key={group} open>
            <summary className="cursor-pointer font-medium">
              {group} ({fields.length} trường)
            </summary>
            <div className="mt-4 space-y-4">
              {directFields.map((field) => (
                <FieldCard
                  key={`${field.key}-${field.index ?? ""}`}
                  field={field}
                  onField={onField}
                />
              ))}
              {[...branches.entries()].map(([branchLabel, branchFields]) => (
                <details
                  className="rounded-md border border-neutral-200 bg-neutral-50/50 p-3"
                  key={branchLabel}
                  open
                >
                  <summary className="cursor-pointer text-sm font-medium">
                    Nhánh điều kiện (đã quan sát): {branchLabel} (
                    {branchFields.length})
                  </summary>
                  <div className="mt-3 space-y-3">
                    {branchFields.map((field) => (
                      <FieldCard
                        key={`${field.key}-${field.index ?? ""}-${branchLabel}`}
                        field={field}
                        onField={onField}
                      />
                    ))}
                  </div>
                </details>
              ))}
            </div>
          </details>
        );
      })}

      <section className="panel">
        <h3 className="section-title">Đường đã quan sát</h3>
        {schema.observed_paths?.length ? (
          <ul className="list-inside list-disc space-y-1 text-sm">
            {schema.observed_paths.map((path) => (
              <li key={path}>{path}</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm">chưa quan sát</p>
        )}
        <h3 className="section-title mt-5">Nhánh chưa khám phá</h3>
        {schema.unexplored_paths?.length ? (
          <ul className="list-inside list-disc space-y-1 text-sm">
            {schema.unexplored_paths.map((path) => (
              <li key={path}>{path} — chưa quan sát</li>
            ))}
          </ul>
        ) : (
          <p className="text-sm">
            Không có nhánh chưa khám phá được ghi nhận; không khẳng định toàn bộ
            cấu hình đã được duyệt.
          </p>
        )}
      </section>
    </div>
  );
}
