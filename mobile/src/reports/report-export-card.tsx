import { useState } from 'react';

import { ApiError, userMessage } from '@/api/errors';
import { AppText } from '@/components/app-text';
import { Button } from '@/components/button';
import { Card } from '@/components/card';
import { FormMessage } from '@/components/form-message';
import { useAppTheme } from '@/hooks/use-app-theme';
import { shareReportFile, type ExportFormat } from '@/reports/report-export';
import type { Report } from '@/reports/reports-api';

/**
 * Text for a failed export. Download problems are ApiError (the report may be gone meanwhile);
 * anything else failed on the phone, while saving the file or opening the share menu.
 */
export function exportErrorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return 'The file could not be saved on this phone. Try again.';
  }
  return error.status === 404 ? 'This report does not exist anymore.' : userMessage(error);
}

// Export of a stored report (FR-R6): the file of the API, saved or sent from the phone's share menu
export function ReportExportCard({ report }: { report: Pick<Report, 'id' | 'report_period_start'> }) {
  const { spacing } = useAppTheme();
  const [busy, setBusy] = useState<ExportFormat | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  async function share(format: ExportFormat) {
    setBusy(format);
    setMessage(null);
    try {
      const result = await shareReportFile(report, format);
      if (result === 'unavailable') {
        setMessage('This phone cannot share files, so the report cannot be exported here.');
      }
    } catch (error) {
      setMessage(exportErrorMessage(error));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Card style={{ gap: spacing.sm }}>
      <AppText variant="title">Export</AppText>
      <AppText variant="caption" color="textMuted">
        Get the report as a file. Your phone&apos;s share menu opens: save it to your files, send it or open it in
        another app. CSV opens in a spreadsheet.
      </AppText>
      <FormMessage message={message} />
      <Button
        title="Export as PDF"
        variant="secondary"
        onPress={() => share('pdf')}
        loading={busy === 'pdf'}
        disabled={busy !== null}
      />
      <Button
        title="Export as CSV"
        variant="secondary"
        onPress={() => share('csv')}
        loading={busy === 'csv'}
        disabled={busy !== null}
      />
    </Card>
  );
}
