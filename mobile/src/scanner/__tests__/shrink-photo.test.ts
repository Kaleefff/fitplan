import { JPEG_QUALITY, MAX_SIDE_PX, shrinkPhoto, shrunkSize } from '@/scanner/shrink-photo';

const mockResize = jest.fn();
const mockSave = jest.fn();
jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: () => {
      const context = {
        resize: (size: object) => {
          mockResize(size);
          return context;
        },
        renderAsync: async () => ({ saveAsync: (options: object) => mockSave(options) }),
      };
      return context;
    },
  },
}));

const photo = { uri: 'file:///camera.jpg', mimeType: 'image/jpeg', fileName: 'camera.jpg', fileSize: 2_600_000 };

describe('shrunkSize', () => {
  it('fits the longest side into the size the server analyses, keeping the proportions', () => {
    expect(shrunkSize(4000, 3000)).toEqual({ width: MAX_SIDE_PX, height: 768 });
    expect(shrunkSize(3000, 4000)).toEqual({ width: 768, height: MAX_SIDE_PX });
  });

  it('never enlarges a small photo or guesses an unknown size', () => {
    expect(shrunkSize(1024, 768)).toBeNull();
    expect(shrunkSize(640, 480)).toBeNull();
    expect(shrunkSize(Number.NaN, Number.NaN)).toBeNull();
  });
});

describe('shrinkPhoto', () => {
  beforeEach(() => jest.clearAllMocks());

  it('sends a large camera photo as a 1024 px JPEG', async () => {
    mockSave.mockResolvedValue({ uri: 'file:///cache/small.jpg', width: 1024, height: 768 });

    const result = await shrinkPhoto(photo, 4000, 3000);

    expect(mockResize).toHaveBeenCalledWith({ width: 1024, height: 768 });
    expect(mockSave).toHaveBeenCalledWith({ compress: JPEG_QUALITY, format: 'jpeg' });
    expect(result).toEqual({
      uri: 'file:///cache/small.jpg',
      mimeType: 'image/jpeg',
      fileName: 'meal.jpg',
      fileSize: null,
    });
  });

  it('keeps a photo that is small enough as it is', async () => {
    expect(await shrinkPhoto(photo, 800, 600)).toBe(photo);
    expect(mockResize).not.toHaveBeenCalled();
  });

  it('sends the original photo when it cannot be shrunk', async () => {
    mockSave.mockRejectedValue(new Error('out of memory'));
    expect(await shrinkPhoto(photo, 4000, 3000)).toBe(photo);
  });
});
