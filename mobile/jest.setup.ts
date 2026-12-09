// Native modules do not exist in Jest; their official in-memory mocks replace them
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);
jest.mock('react-native-safe-area-context', () => require('react-native-safe-area-context/jest/mock').default);
// Icon fonts cannot be loaded in Jest; a plain element stands in for each icon
jest.mock('@expo/vector-icons/Ionicons', () => 'Ionicons');
// The phone's connection: online in tests unless a test changes it through @/offline/network
jest.mock('expo-network', () => ({
  getNetworkStateAsync: async () => ({ isConnected: true, isInternetReachable: true }),
  addNetworkStateListener: () => ({ remove: () => undefined }),
}));
// SQLite is native; the offline store keeps its data in memory in tests
jest.mock('@/offline/sqlite-store', () => ({
  openSqliteStore: async () => new (require('@/offline/local-store').MemoryStore)(),
}));
