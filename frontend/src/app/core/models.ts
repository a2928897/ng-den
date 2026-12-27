export type MemberRole = 'owner' | 'admin' | 'member' | 'viewer';
export type ContentKind = 'article' | 'image';
export type MediaVariant = 'thumb' | 'display' | 'original';
export type CatalogPartition = 'family' | 'private';

export interface MemberProfile {
  userId: string;
  username: string;
  displayName: string;
  avatarColor: string;
  role: MemberRole;
  status: string;
  mustChangePassword: boolean;
}

export interface PublicMember {
  userId: string;
  displayName: string;
  avatarColor: string;
}

export interface LoginResponse {
  accessToken: string;
  refreshToken: string;
  tokenType: string;
  expiresIn: number;
  mustChangePassword: boolean;
  member: MemberProfile;
}

export interface CatalogManifest {
  schemaVersion: number;
  catalogVersion: number;
  latestYear: number | null;
  partitions: Array<{
    type: ContentKind;
    year: number;
    file: string;
    revision: number;
  }>;
}

export interface CatalogItem {
  id: string;
  type: ContentKind;
  title: string;
  createdAt: string;
  updatedAt: string;
  tags: string[];
  source: string;
  visibility?: string;
  ownerMemberId?: string;
  summary?: string;
  caption?: string;
  alt?: string;
  width?: number;
  height?: number;
  dominantColor?: string;
  blurhash?: string;
  imageCount?: number;
  groupSlug?: string;
  group?: ImageGroupMeta;
  metaRevision?: number;
}

export interface ImageGroupMeta {
  slug: string;
  order: number;
  total: number;
}

export interface GalleryCard {
  cover: CatalogItem;
  members: CatalogItem[];
  count: number;
}

export interface CatalogFile {
  schemaVersion?: number;
  year?: number;
  revision?: number;
  items: CatalogItem[];
}

export interface TagCount {
  articles: number;
  images: number;
  total: number;
}

export interface TagStatsFile {
  schemaVersion?: number;
  revision?: number;
  tags?: Record<string, TagCount>;
}

export interface TagOption {
  name: string;
  count: number;
}

export interface ArticleDetail {
  catalog: CatalogItem;
  meta: Record<string, unknown>;
  markdown: string;
}

export interface ImageDetail {
  catalog: CatalogItem;
  meta: Record<string, unknown>;
}

export interface InteractionLike {
  userId: string;
  createdAt: string;
}

export interface InteractionComment {
  id: string;
  parentId: string | null;
  authorId: string;
  body: string;
  createdAt: string;
  updatedAt: string;
  deletedAt: string | null;
  deletedBy: string | null;
}

export interface InteractionFile {
  schemaVersion: number;
  targetType: ContentKind;
  targetId: string;
  revision: number;
  updatedAt: string | null;
  likes: InteractionLike[];
  comments: InteractionComment[];
}

export interface InteractionSummaryItem {
  likedBy: string[];
  commentCount: number;
  lastCommentAt: string | null;
  revision: number;
}

export interface InteractionSummary {
  schemaVersion: number;
  year: number;
  revision: number;
  items: Record<string, InteractionSummaryItem>;
}
