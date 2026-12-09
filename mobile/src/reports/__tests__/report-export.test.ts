import { ApiError } from '@/api/errors';
import { downloadReportFile, exportFileName, shareReportFile } from '@/reports/report-export';

const mockGet = jest.fn();
jest.mock('@/api/client', () => ({
  api: { GET: (...args: unknown[]) => mockGet(...args) },
  unwrap: (call: Promise<unknown>) => call,
}));

const mockCreate = jest.fn();
const mockWrite = jest.fn();
const mockFiles: { parts: unknown[]; uri: string }[] = [];
jest.mock('expo-file-system', () => ({
  Paths: { cache: { uri: 'file:///cache/' } },
  File: class {
    uri: string;
    constructor(...parts: { uri?: string }[]) {
      this.uri = parts.map((part) => (typeof part === 'string' ? part : part.uri)).join('');
      mockFiles.push({ parts, uri: this.uri });
    }
    create(options: unknown) {
      mockCreate(this.uri, options);
    }
    write(content: unknown) {
      return mockWrite(this.uri, content);
    }
  },
}));
const mockAvailable = jest.fn();
const mockShare = jest.fn();
jest.mock('expo-sharing', () => ({
  isAvailableAsync: () => mockAvailable(),
  shareAsync: (...args: unknown[]) => mockShare(...args),
}));

const report = { id: 5, report_period_start: '2026-11-23' };
const bytes = new Uint8Array([37, 80, 68, 70]).buffer; // "%PDF"

describe('report export (FR-R6)', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockFiles.length = 0;
    mockAvailable.mockResolvedValue(true);
    mockGet.mockResolvedValue(bytes);
    mockWrite.mockResolvedValue(undefined);
    mockShare.mockResolvedValue(undefined);
  });

  it('names the file as the server does', () => {
    expect(exportFileName(report, 'pdf')).toBe('fitplan-report-2026-11-23-5.pdf');
    expect(exportFileName(report, 'csv')).toBe('fitplan-report-2026-11-23-5.csv');
  });

  it('downloads the file of the contract through the API client, as bytes', async () => {
    expect(await downloadReportFile(5, 'csv')).toBe(bytes);
    expect(mockGet).toHaveBeenCalledWith('/reports/{report_id}/export', {
      params: { path: { report_id: 5 }, query: { format: 'csv' } },
      parseAs: 'arrayBuffer',
    });
  });

  it('saves the PDF in the cache and opens the share menu with its type', async () => {
    expect(await shareReportFile(report, 'pdf')).toBe('shared');

    const uri = 'file:///cache/fitplan-report-2026-11-23-5.pdf';
    expect(mockCreate).toHaveBeenCalledWith(uri, { overwrite: true });
    expect(mockWrite).toHaveBeenCalledWith(uri, new Uint8Array(bytes));
    expect(mockShare).toHaveBeenCalledWith(uri, {
      mimeType: 'application/pdf',
      UTI: 'com.adobe.pdf',
      dialogTitle: 'Save or send the report',
    });
  });

  it('shares a CSV as a spreadsheet file', async () => {
    await shareReportFile(report, 'csv');
    expect(mockShare).toHaveBeenCalledWith(
      'file:///cache/fitplan-report-2026-11-23-5.csv',
      expect.objectContaining({ mimeType: 'text/csv', UTI: 'public.comma-separated-values-text' }),
    );
  });

  it('downloads nothing when the phone cannot share files', async () => {
    mockAvailable.mockResolvedValue(false);
    expect(await shareReportFile(report, 'pdf')).toBe('unavailable');
    expect(mockGet).not.toHaveBeenCalled();
  });

  it('writes no file when the download fails', async () => {
    mockGet.mockRejectedValue(new ApiError(404, 'not_found', 'Not found', []));
    await expect(shareReportFile(report, 'pdf')).rejects.toMatchObject({ status: 404 });
    expect(mockWrite).not.toHaveBeenCalled();
    expect(mockShare).not.toHaveBeenCalled();
  });
});
