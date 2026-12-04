import CaseWorkspaceAtoF from "../../components/CaseWorkspaceAtoF";

export default function CasePage({ params }) {
  return <CaseWorkspaceAtoF caseId={params.id} />;
}
