import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { ActivityIndicator } from 'react-native';

import { toApiError, userMessage } from '@/api/errors';
import { Button } from '@/components/button';
import { FormMessage } from '@/components/form-message';
import { Screen } from '@/components/screen';
import { ReportDetails } from '@/reports/report-details';
import { ReportExportCard } from '@/reports/report-export-card';
import { getReport, type Report } from '@/reports/reports-api';

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; report: Report };

async function fetchReport(id: number): Promise<Load> {
  if (!Number.isInteger(id) || id < 1) {
    return { status: 'error', message: 'This report does not exist.' };
  }
  try {
    return { status: 'ready', report: await getReport(id) };
  } catch (error) {
    const apiError = toApiError(error);
    return {
      status: 'error',
      message: apiError.status === 404 ? 'This report does not exist anymore.' : userMessage(apiError),
    };
  }
}

// Report detail (M-19, FR-R1): the stored figures of one period, and their export (FR-R6)
export default function ReportScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const reportId = Number(id);
  const [load, setLoad] = useState<Load>({ status: 'loading' });

  useEffect(() => {
    let current = true;
    fetchReport(reportId).then((next) => current && setLoad(next));
    return () => {
      current = false;
    };
  }, [reportId]);

  return (
    <Screen>
      {load.status === 'loading' ? <ActivityIndicator accessibilityLabel="Loading the report" /> : null}
      {load.status === 'error' ? (
        <>
          <FormMessage message={load.message} />
          <Button
            title="Try again"
            variant="secondary"
            onPress={() => {
              setLoad({ status: 'loading' });
              fetchReport(reportId).then(setLoad);
            }}
          />
        </>
      ) : null}
      {load.status === 'ready' ? (
        <>
          <ReportDetails report={load.report} />
          <ReportExportCard report={load.report} />
        </>
      ) : null}
    </Screen>
  );
}
