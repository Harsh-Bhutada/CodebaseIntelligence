import type { FileSummaryDTO } from "../types/contracts";

export interface DirectoryTreeNode {
  kind: "directory";
  name: string;
  path: string;
  children: TreeNode[];
  fileCount: number;
  totalLines: number;
}

export interface FileTreeNode {
  kind: "file";
  name: string;
  path: string;
  file: FileSummaryDTO;
}

export type TreeNode = DirectoryTreeNode | FileTreeNode;

interface MutableDir {
  name: string;
  path: string;
  dirs: Map<string, MutableDir>;
  files: FileTreeNode[];
}

function finalizeDirectory(dir: MutableDir): DirectoryTreeNode {
  const childDirs = Array.from(dir.dirs.values())
    .sort((a, b) => a.name.localeCompare(b.name))
    .map(finalizeDirectory);

  const childFiles = [...dir.files].sort((a, b) => a.name.localeCompare(b.name));

  let fileCount = childFiles.length;
  let totalLines = childFiles.reduce((acc, item) => acc + item.file.line_count, 0);
  for (const sub of childDirs) {
    fileCount += sub.fileCount;
    totalLines += sub.totalLines;
  }

  return {
    kind: "directory",
    name: dir.name,
    path: dir.path,
    children: [...childDirs, ...childFiles],
    fileCount,
    totalLines,
  };
}

/**
 * Convert a flat list of POSIX relative `FileSummaryDTO` entries into a
 * deterministically sorted directory-first tree structure.
 */
export function buildFileTree(files: readonly FileSummaryDTO[]): TreeNode[] {
  const root: MutableDir = {
    name: "",
    path: "",
    dirs: new Map(),
    files: [],
  };

  for (const file of files) {
    const segments = file.path.split("/").filter((part) => part.length > 0);
    if (segments.length === 0) {
      continue;
    }

    let current = root;
    for (let i = 0; i < segments.length - 1; i += 1) {
      const seg = segments[i]!;
      const nextPath = current.path ? `${current.path}/${seg}` : seg;
      let existing = current.dirs.get(seg);
      if (!existing) {
        existing = {
          name: seg,
          path: nextPath,
          dirs: new Map(),
          files: [],
        };
        current.dirs.set(seg, existing);
      }
      current = existing;
    }

    const fileName = segments[segments.length - 1]!;
    current.files.push({
      kind: "file",
      name: fileName,
      path: file.path,
      file,
    });
  }

  return finalizeDirectory(root).children;
}

/** Collect all directory paths in a file tree (useful for "Expand all" or initial depth expansion). */
export function collectDirectoryPaths(nodes: readonly TreeNode[], maxDepth = Infinity): string[] {
  const result: string[] = [];

  function walk(list: readonly TreeNode[], depth: number) {
    if (depth >= maxDepth) {
      return;
    }
    for (const node of list) {
      if (node.kind === "directory") {
        result.push(node.path);
        walk(node.children, depth + 1);
      }
    }
  }

  walk(nodes, 0);
  return result;
}
