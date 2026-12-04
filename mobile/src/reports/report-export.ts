import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

import { api, unwrap } from '@/api/client';
import type { Report } from '@/reports/reports-api';

export type ExportFormat = 'pdf' | 'csv';

/** What the share sheet is told about the file, so apps that can open it are offered */
const FILE_TYPES: Record<ExportFormat, { mimeType: string; UTI: string }> = {
  pdf: { mimeType: 'application/pdf', UTI: 'com.adobe.pdf' },
  csv: { mimeType: 'text/csv', UTI: 'public.comma-separated-values-text' },
};

/** The name the server gives the file in Content-Disposition */
export const exportFileName = (report: Pick<Report, 'id' | 'report_period_start'>, format: ExportFormat) =>
  `fitplan-report-${report.report_period_start}-${report.id}.${format}`;

/**
 * The file of GET /reports/{id}/export (FR-R6): a PDF, or a CSV `section,key,value` with a BOM.
 * Sent through the API client, so the token is added and refreshed as for any request.
 */
export function downloadReportFile(reportId: number, format: ExportFormat): Promise<ArrayBuffer> {
  return unwrap(
    api.GET('/reports/{report_id}/export', {
      params: { path: { report_id: reportId }, query: { format } },
      parseAs: 'arrayBuffer',
    }),
  ) as Promise<ArrayBuffer>;
}

/**
 * Saves the report as a file in the app's cache and opens the phone's share menu, where the user
 * saves it, sends it or opens it in another app. 'unavailable' when the phone cannot share files.
 * Throws ApiError when the download fails.
 */
export async function shareReportFile(
  report: Pick<Report, 'id' | 'report_period_start'>,
  format: ExportFormat,
): Promise<'shared' | 'unavailable'> {
  if (!(await Sharing.isAvailableAsync())) {
    return 'unavailable';
  }
  const bytes = await downloadReportFile(report.id, format);
  const file = new File(Paths.cache, exportFileName(report, format));
  file.create({ overwrite: true });
  await file.write(new Uint8Array(bytes));
  await Sharing.shareAsync(file.uri, {
    ...FILE_TYPES[format],
    dialogTitle: format === 'pdf' ? 'Save or send the report' : 'Save or send the report data',
  });
  return 'shared';
}
