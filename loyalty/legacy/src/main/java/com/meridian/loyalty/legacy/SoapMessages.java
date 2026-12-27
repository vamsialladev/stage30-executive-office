package com.meridian.loyalty.legacy;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import javax.xml.XMLConstants;
import javax.xml.transform.Transformer;
import javax.xml.transform.TransformerException;
import javax.xml.transform.TransformerFactory;
import javax.xml.transform.dom.DOMSource;
import javax.xml.transform.stream.StreamResult;
import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.Node;
import org.w3c.dom.NodeList;

/** Builds the SOAP 1.1 request to the MOCK member directory and takes answers apart. */
final class SoapMessages {
    static final String SOAP = "http://schemas.xmlsoap.org/soap/envelope/";
    static final String DIRECTORY = "urn:meridian:member-directory:v1";

    private SoapMessages() {
    }

    static byte[] memberRequest(String memberId) {
        Document document = SafeXml.newBuilder().newDocument();
        Element envelope = document.createElementNS(SOAP, "soap:Envelope");
        Element body = document.createElementNS(SOAP, "soap:Body");
        Element request = document.createElementNS(DIRECTORY, "m:GetMemberRequest");
        Element member = document.createElementNS(DIRECTORY, "m:memberId");
        member.appendChild(document.createTextNode(memberId));
        request.appendChild(member);
        body.appendChild(request);
        envelope.appendChild(body);
        document.appendChild(envelope);
        try {
            TransformerFactory factory = TransformerFactory.newInstance();
            factory.setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true);
            Transformer transformer = factory.newTransformer();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            transformer.transform(new DOMSource(document), new StreamResult(out));
            return out.toByteArray();
        } catch (TransformerException e) {
            throw new IllegalStateException("cannot write the SOAP request", e);
        }
    }

    /** The one Body of a SOAP 1.1 message. */
    static Element body(byte[] message) throws IOException {
        Element envelope = SafeXml.parse(message).getDocumentElement();
        if (!isElement(envelope, SOAP, "Envelope")) {
            throw new IOException("not a SOAP message");
        }
        return onlyChild(envelope, SOAP, "Body");
    }

    /** The Fault directly inside the Body, or null. */
    static Element fault(Element body) throws IOException {
        for (Node node = body.getFirstChild(); node != null; node = node.getNextSibling()) {
            if (isElement(node, SOAP, "Fault")) {
                return onlyChild(body, SOAP, "Fault");
            }
        }
        return null;
    }

    /** The text of faultstring, which has no namespace in SOAP 1.1. */
    static String faultText(Element fault) throws IOException {
        return onlyChild(fault, null, "faultstring").getTextContent();
    }

    /** The text of the one element with this name in the directory's namespace. */
    static String value(Element body, String name) throws IOException {
        NodeList found = body.getElementsByTagNameNS(DIRECTORY, name);
        if (found.getLength() != 1) {
            throw new IOException("expected one " + name);
        }
        return found.item(0).getTextContent();
    }

    private static Element onlyChild(Element parent, String namespace, String name)
            throws IOException {
        Element found = null;
        for (Node node = parent.getFirstChild(); node != null; node = node.getNextSibling()) {
            if (isElement(node, namespace, name)) {
                if (found != null) {
                    throw new IOException("more than one " + name);
                }
                found = (Element) node;
            }
        }
        if (found == null) {
            throw new IOException("no " + name);
        }
        return found;
    }

    private static boolean isElement(Node node, String namespace, String name) {
        if (node.getNodeType() != Node.ELEMENT_NODE || !name.equals(node.getLocalName())) {
            return false;
        }
        return namespace == null
                ? node.getNamespaceURI() == null
                : namespace.equals(node.getNamespaceURI());
    }
}
