import type { WorkspaceMode, WorkspaceTask } from '../../types';

export const SOURCE_UPLOAD_EXTENSIONS = ['.pdf', '.docx', '.txt', '.png', '.jpg', '.jpeg'];

export interface WorkspaceAction { task: WorkspaceTask; title: string; description: string; prompt: string; icon: string }
export const WORKSPACES: Record<WorkspaceMode, { label: string; eyebrow: string; title: string; description: string; icon: string; actions: WorkspaceAction[] }> = {
  student: {
    label: 'Student', eyebrow: 'A little clarity. A lot of possibility.', title: 'Make sense of what you study.',
    description: 'Find original passages in your course materials, or read the same selected evidence in simple language.', icon: 'school',
    actions: [
      { task: 'answer', title: 'Find an exam answer', description: 'Choose overview, explanation, or detail.', prompt: 'Explain the main concept in my documents, with the essential points and supporting evidence.', icon: 'edit_note' },
      { task: 'explain', title: 'Untangle a concept', description: 'Step through a difficult idea.', prompt: 'Explain the most important concept in these documents step by step, using only examples supported by the sources.', icon: 'lightbulb' },
      { task: 'revision', title: 'Find revision passages', description: 'Key concepts, clearly organised.', prompt: 'Find the definitions and key concept explanations in these documents, with source citations.', icon: 'sticky_note_2' },
      { task: 'practice', title: 'Find source examples', description: 'Examples already in your notes.', prompt: 'Find examples in my documents and include the passages that explain them.', icon: 'quiz' },
    ],
  },
  research: {
    label: 'Research', eyebrow: 'Follow the evidence. Find your perspective.', title: 'Connect ideas. Question assumptions.',
    description: 'Find related passages, stated findings and limitations across your source collection.', icon: 'biotech',
    actions: [
      { task: 'synthesis', title: 'Find related passages', description: 'Find source passages on a shared topic.', prompt: 'Find passages about the main topics across my documents, retaining each source attribution.', icon: 'hub' },
      { task: 'comparison', title: 'Compare perspectives', description: 'Methods, findings, and trade-offs.', prompt: 'Compare the methods and findings in my documents. Attribute each point to its source and identify limitations.', icon: 'compare_arrows' },
      { task: 'critique', title: 'Find claims and limitations', description: 'Claims, evidence, and limitations.', prompt: 'Find the explicitly stated claims, evidence and limitations in my documents.', icon: 'fact_check' },
      { task: 'gaps', title: 'Find stated open questions', description: 'Questions the sources leave open.', prompt: 'Find explicitly stated open questions and future work in these documents.', icon: 'travel_explore' },
    ],
  },
};
